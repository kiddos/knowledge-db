"""End-to-end unit and API tests using synthetic SNOMED-CT, LOINC, and ICD-10-CM fixtures."""

from __future__ import annotations

import pathlib
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from knowledge_db.api import create_app
from knowledge_db.client import KnowledgeDBClient
from knowledge_db.config import EMBED_DIM
from knowledge_db.icd10cm.builder import build_icd10cm_sqlite, build_icd10cm_vectors
from knowledge_db.icd10pcs.builder import build_icd10pcs_sqlite, build_icd10pcs_vectors
from knowledge_db.loinc.builder import build_loinc_sqlite, build_loinc_vectors
from knowledge_db.snomed.builder import build_snomed_sqlite, build_snomed_vectors


class DeterministicFakeEmbedder:
    model_id = "fake-qwen3-embedding"

    def encode(
        self,
        texts,
        batch_size=64,
        sort_by_length=True,
        return_dtype=np.float16,
    ):
        vecs = np.zeros((len(texts), EMBED_DIM), dtype=np.float32)
        for i, text in enumerate(texts):
            low = text.lower()
            for j in range(len(low)):
                ch = ord(low[j]) % EMBED_DIM
                vecs[i, ch] += 1.0
                if j + 1 < len(low):
                    bg = (ord(low[j]) * 131 + ord(low[j + 1])) % EMBED_DIM
                    vecs[i, bg] += 2.0
            norm = np.linalg.norm(vecs[i])
            if norm > 0:
                vecs[i] /= norm
        return vecs.astype(return_dtype)

    def encode_query(self, query: str, instruction: str) -> np.ndarray:
        return self.encode([query], return_dtype=np.float32)[0]


class DeterministicFakeReranker:

    def score(self, query: str, documents, instruction: str) -> list[float]:
        q_chars = set(query.lower())
        scores = []
        for doc in documents:
            overlap = len(q_chars & set(doc.lower()))
            scores.append(round(min(0.99, overlap / max(len(q_chars), 1)), 4))
        return scores


def _write_snomed_fixture(base_dir: pathlib.Path) -> pathlib.Path:
    rel_dir = base_dir / "SnomedCT_Test_20230131" / "Snapshot"
    term_dir = rel_dir / "Terminology"
    lang_dir = rel_dir / "Refset" / "Language"
    map_dir = rel_dir / "Refset" / "Map"
    content_dir = rel_dir / "Refset" / "Content"
    for d in (term_dir, lang_dir, map_dir, content_dir):
        d.mkdir(parents=True, exist_ok=True)

    (term_dir / "sct2_Concept_Snapshot_INT_20230131.txt").write_text(
        "\n".join([
            "id\teffectiveTime\tactive\tmoduleId\tdefinitionStatusId",
            "138875005\t20230131\t1\t900000000000207008\t900000000000074008",
            "404684003\t20230131\t1\t900000000000207008\t900000000000074008",
            "73211009\t20230131\t1\t900000000000207008\t900000000000074008",
            "44054006\t20230131\t1\t900000000000207008\t900000000000073002",
            "190330002\t20230131\t0\t900000000000207008\t900000000000074008",
            "363698007\t20230131\t1\t900000000000012004\t900000000000074008",
            "113331007\t20230131\t1\t900000000000207008\t900000000000074008",
        ]) + "\n",
        encoding="utf-8",
    )

    (term_dir / "sct2_Description_Snapshot-en_INT_20230131.txt").write_text(
        "\n".join([
            "id\teffectiveTime\tactive\tmoduleId\tconceptId\tlanguageCode\ttypeId\tterm\tcaseSignificanceId",
            "1\t20230131\t1\t900000000000207008\t138875005\ten\t900000000000003001\tSNOMED CT Concept (SNOMED RT+CTV3)\t900000000000448009",
            "2\t20230131\t1\t900000000000207008\t404684003\ten\t900000000000003001\tClinical finding (finding)\t900000000000448009",
            "3\t20230131\t1\t900000000000207008\t404684003\ten\t900000000000013009\tClinical finding\t900000000000448009",
            "4\t20230131\t1\t900000000000207008\t73211009\ten\t900000000000003001\tDiabetes mellitus (disorder)\t900000000000448009",
            "5\t20230131\t1\t900000000000207008\t73211009\ten\t900000000000013009\tDiabetes mellitus\t900000000000448009",
            "6\t20230131\t1\t900000000000207008\t44054006\ten\t900000000000003001\tDiabetes mellitus type 2 (disorder)\t900000000000448009",
            "7\t20230131\t1\t900000000000207008\t44054006\ten\t900000000000013009\tType 2 diabetes mellitus\t900000000000448009",
            "8\t20230131\t1\t900000000000207008\t44054006\ten\t900000000000013009\tNon-insulin dependent diabetes\t900000000000448009",
            # Retired concept keeping active=1 description (RF2 caveat!)
            "9\t20230131\t1\t900000000000207008\t190330002\ten\t900000000000003001\tLegacy non-insulin diabetes (disorder)\t900000000000448009",
            "10\t20230131\t1\t900000000000012004\t363698007\ten\t900000000000003001\tFinding site (attribute)\t900000000000448009",
            "11\t20230131\t1\t900000000000012004\t363698007\ten\t900000000000013009\tFinding site\t900000000000448009",
            "12\t20230131\t1\t900000000000207008\t113331007\ten\t900000000000003001\tStructure of endocrine system (body structure)\t900000000000448009",
            "13\t20230131\t1\t900000000000207008\t113331007\ten\t900000000000013009\tEndocrine system structure\t900000000000448009",
        ]) + "\n",
        encoding="utf-8",
    )

    (lang_dir / "der2_cRefset_LanguageSnapshot-en_INT_20230131.txt").write_text(
        "\n".join([
            "id\teffectiveTime\tactive\tmoduleId\trefsetId\treferencedComponentId\tacceptabilityId",
            "l1\t20230131\t1\t900000000000207008\t900000000000509007\t3\t900000000000548007",
            "l2\t20230131\t1\t900000000000207008\t900000000000509007\t5\t900000000000548007",
            "l3\t20230131\t1\t900000000000207008\t900000000000509007\t7\t900000000000548007",
            "l4\t20230131\t1\t900000000000207008\t900000000000509007\t11\t900000000000548007",
            "l5\t20230131\t1\t900000000000207008\t900000000000509007\t13\t900000000000548007",
        ]) + "\n",
        encoding="utf-8",
    )

    (term_dir / "sct2_Relationship_Snapshot_INT_20230131.txt").write_text(
        "\n".join([
            "id\teffectiveTime\tactive\tmoduleId\tsourceId\tdestinationId\trelationshipGroup\ttypeId\tcharacteristicTypeId\tmodifierId",
            "r1\t20230131\t1\t900000000000207008\t404684003\t138875005\t0\t116680003\t900000000000011006\t900000000000451002",
            "r2\t20230131\t1\t900000000000207008\t73211009\t404684003\t0\t116680003\t900000000000011006\t900000000000451002",
            "r3\t20230131\t1\t900000000000207008\t44054006\t73211009\t0\t116680003\t900000000000011006\t900000000000451002",
            "r4\t20230131\t1\t900000000000207008\t44054006\t113331007\t1\t363698007\t900000000000011006\t900000000000451002",
        ]) + "\n",
        encoding="utf-8",
    )

    (term_dir / "sct2_RelationshipConcreteValues_Snapshot_INT_20230131.txt").write_text(
        "id\teffectiveTime\tactive\tmoduleId\tsourceId\tvalue\trelationshipGroup\ttypeId\tcharacteristicTypeId\tmodifierId\n",
        encoding="utf-8",
    )
    (term_dir / "sct2_TextDefinition_Snapshot-en_INT_20230131.txt").write_text(
        "id\teffectiveTime\tactive\tmoduleId\tconceptId\tlanguageCode\ttypeId\tterm\tcaseSignificanceId\n",
        encoding="utf-8",
    )
    (map_dir / "der2_iisssccRefset_ExtendedMapSnapshot_INT_20230131.txt").write_text(
        "\n".join([
            "id\teffectiveTime\tactive\tmoduleId\trefsetId\treferencedComponentId\tmapGroup\tmapPriority\tmapRule\tmapAdvice\tmapTarget\tcorrelationId\tmapCategoryId",
            "m1\t20230131\t1\t449080006\t447562003\t44054006\t1\t1\tTRUE\tALWAYS E11.9\tE11.9\t447561005\t447637006",
        ]) + "\n",
        encoding="utf-8",
    )
    (map_dir / "der2_sRefset_SimpleMapSnapshot_INT_20230131.txt").write_text(
        "id\teffectiveTime\tactive\tmoduleId\trefsetId\treferencedComponentId\tmapTarget\n",
        encoding="utf-8",
    )
    (content_dir / "der2_cRefset_AttributeValueSnapshot_INT_20230131.txt").write_text(
        "\n".join([
            "id\teffectiveTime\tactive\tmoduleId\trefsetId\treferencedComponentId\tvalueId",
            "av1\t20230131\t1\t900000000000207008\t900000000000489007\t190330002\t900000000000495008",
        ]) + "\n",
        encoding="utf-8",
    )
    (content_dir / "der2_cRefset_AssociationSnapshot_INT_20230131.txt").write_text(
        "\n".join([
            "id\teffectiveTime\tactive\tmoduleId\trefsetId\treferencedComponentId\ttargetComponentId",
            "as1\t20230131\t1\t900000000000207008\t900000000000526001\t190330002\t44054006",
        ]) + "\n",
        encoding="utf-8",
    )
    return base_dir


def _write_loinc_fixture(base_dir: pathlib.Path) -> pathlib.Path:
    (base_dir / "LoincTable").mkdir(parents=True, exist_ok=True)
    for sub in (
            "PartFile",
            "AnswerFile",
            "PanelsAndForms",
            "GroupFile",
            "ComponentHierarchyBySystem",
            "ConsumerName",
            "DocumentOntology",
            "LoincRsnaRadiologyPlaybook",
            "LoincIeeeMedicalDeviceCodeMappingTable",
            "LoincUniversalLabOrdersValueSet",
            "LinguisticVariants",
    ):
        (base_dir / "AccessoryFiles" / sub).mkdir(parents=True, exist_ok=True)

    loinc_header = (
        "LOINC_NUM,COMPONENT,PROPERTY,TIME_ASPCT,SYSTEM,SCALE_TYP,METHOD_TYP,CLASS,"
        "VersionLastChanged,CHNG_TYPE,DefinitionDescription,STATUS,CONSUMER_NAME,CLASSTYPE,"
        "FORMULA,EXMPL_ANSWERS,SURVEY_QUEST_TEXT,SURVEY_QUEST_SRC,UNITSREQUIRED,RELATEDNAMES2,"
        "SHORTNAME,ORDER_OBS,HL7_FIELD_SUBFIELD_ID,EXTERNAL_COPYRIGHT_NOTICE,EXAMPLE_UNITS,"
        "LONG_COMMON_NAME,EXAMPLE_UCUM_UNITS,STATUS_REASON,STATUS_TEXT,CHANGE_REASON_PUBLIC,"
        "COMMON_TEST_RANK,COMMON_ORDER_RANK,HL7_ATTACHMENT_STRUCTURE,EXTERNAL_COPYRIGHT_LINK,"
        "PanelType,AskAtOrderEntry,AssociatedObservations,VersionFirstReleased,ValidHL7AttachmentRequest,DisplayName"
    )
    (base_dir / "LoincTable" / "Loinc.csv").write_text(
        "\n".join([
            loinc_header,
            '"4548-4","Hemoglobin A1c/Hemoglobin.total","MFr","Pt","Bld","Qn","","CHEM","2.83","ADD","","ACTIVE","","1","","","","","Y","HbA1c; Glycated hemoglobin","Hgb A1c MFr Bld","Both","","","%","Hemoglobin A1c/Hemoglobin.total in Blood","%","","","","1","1","","","","","","1.0","","Hemoglobin A1c (Blood)"',
            '"58410-2","CBC panel - Blood","Panel","Pt","Bld","-","Automated count","HEM/BC","2.83","ADD","","ACTIVE","","1","","","","","N","Complete blood count","CBC panel - Bld Auto","Order","","","","CBC panel - Blood by Automated count","","","","1","1","","","Panel","","","2.40","","CBC panel"',
            '"718-7","Hemoglobin","MCnc","Pt","Bld","Qn","","HEM/BC","2.83","ADD","","ACTIVE","","1","","","","","Y","Hgb","Hgb Bld-mCnc","Both","","","g/dL","Hemoglobin [Mass/volume] in Blood","g/dL","","","","1","1","","","","","","1.0","","Hemoglobin (Blood)"',
            '"33914-3","Glomerular filtration rate","ArVRat","Pt","Ser/Plas","Qn","MDRD","CHEM","2.83","ADD","","DISCOURAGED","","1","","","","","Y","eGFR","GFR SerPl MDRD","Observation","","","","Glomerular filtration rate by MDRD","mL/min/1.73m2","","","","0","0","","","","","","2.17","","eGFR MDRD"',
        ]) + "\n",
        encoding="utf-8",
    )
    (base_dir / "LoincTable" / "MapTo.csv").write_text(
        '"LOINC","MAP_TO","COMMENT"\n"33914-3","62238-1","Use CKD-EPI"\n',
        encoding="utf-8",
    )
    (base_dir / "LoincTable" / "SourceOrganization.csv").write_text(
        '"COPYRIGHT_ID","NAME","COPYRIGHT","TERMS_OF_USE","URL"\n', encoding="utf-8")
    (base_dir / "AccessoryFiles" / "ConsumerName" / "ConsumerName.csv").write_text(
        '"LoincNumber","ConsumerName"\n"4548-4","Hemoglobin A1c test"\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "PartFile" / "Part.csv").write_text(
        '"PartNumber","PartTypeName","PartName","PartDisplayName","Status"\n"LP16413-4","COMPONENT","Hemoglobin A1c","Hemoglobin A1c","ACTIVE"\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "PartFile" / "LoincPartLink_Primary.csv").write_text(
        '"LoincNumber","LongCommonName","PartNumber","PartName","PartCodeSystem","PartTypeName","LinkTypeName","Property"\n"4548-4","Hemoglobin A1c/Hemoglobin.total in Blood","LP16413-4","Hemoglobin A1c","http://loinc.org","COMPONENT","Primary",""\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "PartFile" / "PartRelatedCodeMapping.csv").write_text(
        '"PartNumber","PartName","PartTypeName","ExtCodeId","ExtCodeDisplayName","ExtCodeSystem","Equivalence","ContentOrigin","ExtCodeSystemVersion","ExtCodeSystemCopyrightNotice"\n"LP16413-4","Hemoglobin A1c","COMPONENT","44054006","Diabetes related test","http://snomed.info/sct","relatedto","LN","",""\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "PanelsAndForms" / "PanelsAndForms.csv").write_text(
        '"ParentId","ParentLoinc","ParentName","ID","SEQUENCE","Loinc","LoincName","DisplayNameForForm","ObservationRequiredInPanel","ObservationIdInForm","SkipLogicHelpText","DefaultValue","EntryType","DataTypeInForm","DataTypeSource","AnswerSequenceOverride","ConditionForInclusion","AllowableAlternative","ObservationCategory","Context","ConsistencyChecks","RelevanceEquation","CodingInstructions","QuestionCardinality","AnswerCardinality","AnswerListIdOverride","AnswerListTypeOverride","EXTERNAL_COPYRIGHT_NOTICE","AdditionalCopyright"\n"1","58410-2","CBC panel - Blood","1","0","58410-2","CBC panel - Blood","","R","","","","","","","","","","","","","","","","","","","",""\n"1","58410-2","CBC panel - Blood","2","1","718-7","Hemoglobin [Mass/volume] in Blood","Hemoglobin","R","","","","","","","","","","","","","","","","","","","",""\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "ComponentHierarchyBySystem" / "ComponentHierarchyBySystem.csv"
    ).write_text(
        '"PATH_TO_ROOT","SEQUENCE","IMMEDIATE_PARENT","CODE","CODE_TEXT"\n"LP432695-7","1","","LP16413-4","Hemoglobin A1c"\n"LP432695-7.LP16413-4","1","LP16413-4","4548-4","Hemoglobin A1c/Hemoglobin.total in Blood"\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "AnswerFile" / "AnswerList.csv").write_text(
        '"AnswerListId","AnswerListName","AnswerListOID","ExtDefinedYN","ExtDefinedAnswerListCodeSystem","ExtDefinedAnswerListLink","AnswerStringId","LocalAnswerCode","LocalAnswerCodeSystem","SequenceNumber","DisplayText","ExtCodeId","ExtCodeDisplayName","ExtCodeSystem","ExtCodeSystemVersion","ExtCodeSystemCopyrightNotice","SubsequentTextPrompt","Description","Score"\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "AnswerFile" / "LoincAnswerListLink.csv").write_text(
        '"LoincNumber","LongCommonName","AnswerListId","AnswerListName","AnswerListLinkType","ApplicableContext"\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "GroupFile" / "ParentGroup.csv").write_text(
        '"ParentGroupId","ParentGroup","Status"\n', encoding="utf-8")
    (base_dir / "AccessoryFiles" / "GroupFile" / "Group.csv").write_text(
        '"ParentGroupId","GroupId","Group","Archetype","Status","VersionFirstReleased"\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "GroupFile" / "GroupLoincTerms.csv").write_text(
        '"Category","GroupId","Archetype","LoincNumber","LongCommonName"\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "DocumentOntology" / "DocumentOntology.csv").write_text(
        '"LoincNumber","PartNumber","PartTypeName","PartSequenceOrder","PartName"\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "LoincRsnaRadiologyPlaybook" / "LoincRsnaRadiologyPlaybook.csv"
    ).write_text(
        '"LoincNumber","LongCommonName","PartNumber","PartTypeName","PartName","PartSequenceOrder","RID","PreferredName","RPID","LongName"\n',
        encoding="utf-8",
    )
    (base_dir / "AccessoryFiles" / "LoincIeeeMedicalDeviceCodeMappingTable" /
     "LoincIeeeMedicalDeviceCodeMappingTable.csv").write_text(
         '"LOINC_NUM","IEEE_CF_CODE10","IEEE_REFID"\n', encoding="utf-8")
    (base_dir / "AccessoryFiles" / "LoincUniversalLabOrdersValueSet" /
     "LoincUniversalLabOrdersValueSet.csv").write_text(
         '"LOINC_NUM","LONG_COMMON_NAME","ORDER_OBS"\n', encoding="utf-8")
    (base_dir / "AccessoryFiles" / "LinguisticVariants" / "zhCN5LinguisticVariant.csv").write_text(
        '"LOINC_NUM","COMPONENT","PROPERTY","TIME_ASPCT","SYSTEM","SCALE_TYP","METHOD_TYP","CLASS","SHORTNAME","LONG_COMMON_NAME","RELATEDNAMES2","LinguisticVariantDisplayName","ConsumerName"\n"4548-4","糖化血红蛋白/总血红蛋白","质量分数","时间点","全血","定量型","","化学","","","糖化血红蛋白; 糖化血色素","",""\n',
        encoding="utf-8",
    )
    return base_dir


def _write_icd10cm_fixture(base_dir: pathlib.Path) -> pathlib.Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    tabular_xml = """<?xml version="1.0" encoding="utf-8"?>
<ICD10CM.tabular>
  <version>2027</version>
  <chapter>
    <name>4</name>
    <desc>Endocrine, nutritional and metabolic diseases (E00-E89)</desc>
    <section id="E08-E13">
      <desc>Diabetes mellitus (E08-E13)</desc>
      <diag>
        <name>E11</name>
        <desc>Type 2 diabetes mellitus</desc>
        <excludes1><note>type 1 diabetes mellitus (E10.-)</note></excludes1>
        <diag>
          <name>E11.9</name>
          <desc>Type 2 diabetes mellitus without complications</desc>
          <inclusionTerm>
            <note>Adult-onset diabetes NOS</note>
          </inclusionTerm>
        </diag>
      </diag>
    </section>
  </chapter>
  <chapter>
    <name>17</name>
    <desc>Congenital malformations, deformations and chromosomal abnormalities (Q00-Q99)</desc>
    <section id="Q80-Q89">
      <desc>Other congenital malformations (Q80-Q89)</desc>
      <diag>
        <name>Q87.19</name>
        <desc>Other congenital malformation syndromes predominantly associated with short stature</desc>
      </diag>
    </section>
  </chapter>
  <chapter>
    <name>19</name>
    <desc>Injury, poisoning and certain other consequences of external causes (S00-T88)</desc>
    <section id="S00-S09">
      <desc>Injuries to the head (S00-S09)</desc>
      <diag>
        <name>S02</name>
        <desc>Fracture of skull and facial bones</desc>
        <sevenChrDef>
          <extension char="A">initial encounter for closed fracture</extension>
          <extension char="D">subsequent encounter for fracture with routine healing</extension>
          <extension char="S">sequela</extension>
        </sevenChrDef>
        <diag>
          <name>S02.0</name>
          <desc>Fracture of vault of skull</desc>
        </diag>
      </diag>
    </section>
    <section id="T36-T50">
      <desc>Poisoning by, adverse effect of and underdosing of drugs, medicaments and biological substances (T36-T50)</desc>
      <diag>
        <name>T39.1</name>
        <desc>Poisoning by, adverse effect of and underdosing of 4-Aminophenol derivatives</desc>
        <sevenChrDef>
          <extension char="A">initial encounter</extension>
          <extension char="D">subsequent encounter</extension>
          <extension char="S">sequela</extension>
        </sevenChrDef>
        <diag placeholder="true">
          <name>T39.1X</name>
          <desc>Poisoning by, adverse effect of and underdosing of 4-Aminophenol derivatives</desc>
          <diag>
            <name>T39.1X1</name>
            <desc>Poisoning by 4-Aminophenol derivatives, accidental (unintentional)</desc>
          </diag>
        </diag>
      </diag>
    </section>
  </chapter>
  <chapter>
    <name>22</name>
    <desc>Codes for special purposes (U00-U85)</desc>
    <section id="U00-U49">
      <desc>Provisional assignment of new diseases of uncertain etiology or emergency use (U00-U49)</desc>
      <diag>
        <name>U07.1</name>
        <desc>COVID-19</desc>
      </diag>
    </section>
  </chapter>
</ICD10CM.tabular>
"""
    index_xml = """<?xml version="1.0" encoding="utf-8"?>
<ICD10CM.index>
  <version>2027</version>
  <letter>
    <title>A</title>
    <mainTerm>
      <title>Aarskog's syndrome</title>
      <code>Q87.19</code>
    </mainTerm>
  </letter>
</ICD10CM.index>
"""
    drug_xml = """<?xml version="1.0" encoding="utf-8"?>
<ICD10CM.index>
  <version>2027</version>
  <letter>
    <title>A</title>
    <mainTerm>
      <title>Acetaminophen</title>
      <cell col="2">T39.1X1</cell>
      <cell col="3">--</cell>
      <cell col="4">--</cell>
      <cell col="5">--</cell>
      <cell col="6">--</cell>
      <cell col="7">--</cell>
    </mainTerm>
  </letter>
</ICD10CM.index>
"""
    neoplasm_xml = """<?xml version="1.0" encoding="utf-8"?>
<ICD10CM.index>
  <version>2027</version>
  <letter>
    <title>N</title>
    <mainTerm>
      <title>Neoplasm, neoplastic</title>
      <term level="1">
        <title>abdomen, abdominal</title>
        <cell col="2">C76.2</cell>
        <cell col="3">C79.8-</cell>
        <cell col="4">-</cell>
        <cell col="5">D36.7</cell>
        <cell col="6">D48.7</cell>
        <cell col="7">D49.89</cell>
      </term>
    </mainTerm>
  </letter>
</ICD10CM.index>
"""
    with zipfile.ZipFile(base_dir / "icd10cm-table-and-index-2027.zip", "w") as zf:
        zf.writestr("icd10cm-table-and-index-2027/icd10cm-tabular_-2027.xml", tabular_xml)
        zf.writestr("icd10cm-table-and-index-2027/icd10cm-index-2027.xml", index_xml)
        zf.writestr("icd10cm-table-and-index-2027/icd10cm-drug-2027.xml", drug_xml)
        zf.writestr("icd10cm-table-and-index-2027/icd10cm-neoplasm-2027.xml", neoplasm_xml)

    # Minimal Conversion Table XLSX with a serial date and trailing whitespace
    ss_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="5" uniqueCount="5">
  <si><t>Current code assignment</t></si>
  <si><t>Effective</t></si>
  <si><t>Previous Code(s) Assignment</t></si>
  <si><t>U07.1 </t></si>
  <si><t>B97.29</t></si>
</sst>"""
    sheet1_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="2"><c r="A2" t="s"><v>0</v></c><c r="B2" t="s"><v>1</v></c><c r="C2" t="s"><v>2</v></c></row>
    <row r="3"><c r="A3" t="s"><v>3</v></c><c r="B3"><v>43922</v></c><c r="C3" t="s"><v>4</v></c></row>
  </sheetData>
</worksheet>"""
    with zipfile.ZipFile(base_dir / "ICD-10-CM-CONVERSION-TABLE-FY2027.xlsx", "w") as xz:
        xz.writestr("xl/sharedStrings.xml", ss_xml)
        xz.writestr("xl/worksheets/sheet1.xml", sheet1_xml)

    return base_dir


def _format_pcs_order_line(
    order_num: int,
    code: str,
    flag: str,
    short_desc: str,
    long_desc: str,
) -> str:
    return f"{order_num:05d} {code:<7} {flag} {short_desc:<60} {long_desc}"


def _write_icd10pcs_fixture(base_dir: pathlib.Path) -> pathlib.Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    rows = [
        (1, "021", "0", "Heart and Great Vessels, Bypass", "Heart and Great Vessels, Bypass"),
        (
            2,
            "021009W",
            "1",
            "Bypass Cor Art 1 Art from Aorta w Autol Ven, Open",
            "Bypass Coronary Artery, One Artery from Aorta with Autologous Venous Tissue, Open Approach",
        ),
        (3, "027", "0", "Heart and Great Vessels, Dilation", "Heart and Great Vessels, Dilation"),
        (
            4,
            "027034Z",
            "1",
            "Dilation of 1 Cor Art w Drug-eluting Dev, Perc",
            "Dilation of Coronary Artery, One Artery with Drug-eluting Intraluminal Device, Percutaneous Approach",
        ),
        (
            5,
            "02703Z7",
            "1",
            "Dilation of 1 Cor Art, Cut Bln, Perc Approach",
            "Dilation of Coronary Artery, One Artery, Cutting Balloon, Percutaneous Approach",
        ),
        (6, "0DT", "0", "Gastrointestinal System, Resection", "Gastrointestinal System, Resection"),
        (7, "0DTJ0ZZ", "1", "Resection of Appendix, Open Approach",
         "Resection of Appendix, Open Approach"),
        (8, "0DTJ4ZZ", "1", "Resection of Appendix, Perc Endo Approach",
         "Resection of Appendix, Percutaneous Endoscopic Approach"),
        (
            9,
            "B03",
            "0",
            "Imaging, Central Nervous System, MRI",
            "Imaging, Central Nervous System, Magnetic Resonance Imaging (MRI)",
        ),
        (10, "B030ZZZ", "1", "MRI of Brain", "Magnetic Resonance Imaging (MRI) of Brain"),
        (
            11,
            "X2F",
            "0",
            "New Technology, Cardiovascular System, Fragmentation",
            "New Technology, Cardiovascular System, Fragmentation",
        ),
        (
            12,
            "X2F63QC",
            "1",
            "Fragment R Com Carot w Intrvasc Litho, Perc, New Tech 12",
            "Fragmentation of Right Common Carotid Artery using Intravascular Lithotripsy, Percutaneous Approach, New Technology Group 12",
        ),
    ]
    order_text = "\n".join(_format_pcs_order_line(*r) for r in rows) + "\n"
    (base_dir / "icd10pcs_order_2027.txt").write_text(order_text, encoding="utf-8")

    addenda_rows = [
        rows[4],
        rows[10],
        rows[11],
    ]
    addenda_lines = [f"Add:         {c:<7} {sd:<60} {ld}" for _, c, _, sd, ld in addenda_rows]
    addenda_lines.extend(["", "Headers", "    11 headers", "    12 headers"])
    (base_dir / "order_addenda_2027.txt").write_text("\n".join(addenda_lines) + "\n",
                                                     encoding="utf-8")
    return base_dir


@pytest.fixture(scope="module")
def built_test_client(tmp_path_factory: pytest.TempPathFactory) -> KnowledgeDBClient:
    root = tmp_path_factory.mktemp("kdb")
    snomed_data = _write_snomed_fixture(root / "snomed_data")
    loinc_data = _write_loinc_fixture(root / "loinc_data")
    icd10cm_data = _write_icd10cm_fixture(root / "icd10cm_data")
    icd10pcs_data = _write_icd10pcs_fixture(root / "icd10pcs_data")

    snomed_sqlite = root / "snomed.sqlite"
    snomed_vecs = root / "snomed.vectors.f16.npy"
    snomed_usearch = root / "snomed.usearch"

    loinc_sqlite = root / "loinc.sqlite"
    loinc_vecs = root / "loinc.vectors.f16.npy"
    loinc_usearch = root / "loinc.usearch"

    icd10cm_sqlite = root / "icd10cm.sqlite"
    icd10cm_vecs = root / "icd10cm.vectors.f16.npy"
    icd10cm_usearch = root / "icd10cm.usearch"

    icd10pcs_sqlite = root / "icd10pcs.sqlite"
    icd10pcs_vecs = root / "icd10pcs.vectors.f16.npy"
    icd10pcs_usearch = root / "icd10pcs.usearch"

    embedder = DeterministicFakeEmbedder()
    reranker = DeterministicFakeReranker()

    build_snomed_sqlite(data_dir=snomed_data, sqlite_path=snomed_sqlite)
    build_snomed_vectors(
        sqlite_path=snomed_sqlite,
        vectors_path=snomed_vecs,
        usearch_path=snomed_usearch,
        embedder=embedder,
        batch_size=8,
        chunk_size=16,
    )

    build_loinc_sqlite(data_dir=loinc_data, sqlite_path=loinc_sqlite)
    build_loinc_vectors(
        sqlite_path=loinc_sqlite,
        vectors_path=loinc_vecs,
        usearch_path=loinc_usearch,
        embedder=embedder,
        batch_size=8,
        chunk_size=16,
    )

    build_icd10cm_sqlite(data_dir=icd10cm_data, sqlite_path=icd10cm_sqlite)
    build_icd10cm_vectors(
        sqlite_path=icd10cm_sqlite,
        vectors_path=icd10cm_vecs,
        usearch_path=icd10cm_usearch,
        embedder=embedder,
        batch_size=8,
        chunk_size=16,
    )

    build_icd10pcs_sqlite(data_dir=icd10pcs_data, sqlite_path=icd10pcs_sqlite)
    build_icd10pcs_vectors(
        sqlite_path=icd10pcs_sqlite,
        vectors_path=icd10pcs_vecs,
        usearch_path=icd10pcs_usearch,
        embedder=embedder,
        batch_size=8,
        chunk_size=16,
    )

    return KnowledgeDBClient(
        snomed_sqlite_path=snomed_sqlite,
        snomed_usearch_path=snomed_usearch,
        snomed_vectors_path=snomed_vecs,
        loinc_sqlite_path=loinc_sqlite,
        loinc_usearch_path=loinc_usearch,
        loinc_vectors_path=loinc_vecs,
        icd10cm_sqlite_path=icd10cm_sqlite,
        icd10cm_usearch_path=icd10cm_usearch,
        icd10cm_vectors_path=icd10cm_vecs,
        icd10pcs_sqlite_path=icd10pcs_sqlite,
        icd10pcs_usearch_path=icd10pcs_usearch,
        icd10pcs_vectors_path=icd10pcs_vecs,
        embedder=embedder,
        reranker=reranker,
    )


def test_snomed_query_filters_and_graph(built_test_client: KnowledgeDBClient) -> None:
    res = built_test_client.query_snomed("Type 2 diabetes mellitus", k=3)
    assert res
    assert res[0]["code"] == "44054006"
    assert "E11.9" in res[0]["icd10_maps"]
    scores = [r["score"] for r in res]
    assert scores == sorted(scores, reverse=True)

    # Retired concept 190330002 must not appear in search results
    legacy_res = built_test_client.query_snomed("Legacy non-insulin diabetes", k=5)
    assert all(r["code"] != "190330002" for r in legacy_res)

    # Inactive concept inspection still reveals inactivation reason & REPLACED BY
    retired = built_test_client.snomed.get_concept("190330002")
    assert retired is not None
    assert retired["active"] is False
    assert "Concept non-current" in retired["inactivation_reasons"]
    assert retired["associations"][0]["association"] == "REPLACED BY"
    assert retired["associations"][0]["target_id"] == "44054006"

    # Hierarchy & ICD-10 lookup & filtered queries
    filtered_disorder = built_test_client.query_snomed("diabetes",
                                                       k=5,
                                                       semantic_tag="disorder",
                                                       top_hierarchy="Clinical finding",
                                                       has_icd10=True)
    assert [r["code"] for r in filtered_disorder] == ["44054006"]

    filtered_empty = built_test_client.query_snomed("diabetes", k=5, semantic_tag="procedure")
    assert filtered_empty == []

    hier = built_test_client.snomed.get_hierarchy("44054006", direction="ancestors")
    assert hier is not None
    anc_ids = {a["id"] for a in hier["ancestors"]}
    assert {"73211009", "404684003", "138875005"}.issubset(anc_ids)

    icd_hits = built_test_client.snomed.lookup_by_icd10("E11.9")
    assert icd_hits[0]["code"] == "44054006"


def test_loinc_query_zh_tw_status_and_panels(built_test_client: KnowledgeDBClient) -> None:
    # Traditional Chinese query matches OpenCC-converted zhCN5 term
    zh_res = built_test_client.query_loinc("糖化血色素", k=3)
    assert zh_res
    assert zh_res[0]["code"] == "4548-4"
    assert zh_res[0]["zh_tw"]["component"] == "糖化血紅蛋白/總血紅蛋白"

    # Default status excludes DISCOURAGED 33914-3
    disc_default = built_test_client.query_loinc("MDRD", k=4)
    assert all(r["code"] != "33914-3" for r in disc_default)

    # Opting into DISCOURAGED finds 33914-3
    disc_optin = built_test_client.query_loinc("MDRD", k=4, statuses=["ACTIVE", "DISCOURAGED"])
    assert any(r["code"] == "33914-3" for r in disc_optin)

    # Panel & cross-terminology SNOMED link & LOINC filters
    chem_only = built_test_client.query_loinc("Hemoglobin", k=5, loinc_class="CHEM")
    assert all(r["loinc_class"] == "CHEM" for r in chem_only)

    panel = built_test_client.loinc.get_panel("58410-2")
    assert panel is not None
    assert panel["members"][0]["loinc"] == "718-7"

    snomed_links = built_test_client.loinc.lookup_by_snomed("44054006")
    assert snomed_links[0]["code"] == "4548-4"

    # Exact LOINC code match triggers exact_match boost, while short hyphenated text does not
    code_hit = built_test_client.query_loinc("4548-4", k=2)
    assert code_hit[0]["code"] == "4548-4"
    assert code_hit[0]["scores"]["exact_match"] is True

    text_hyphen = built_test_client.query_loinc("HbA1c-Bld", k=2)
    assert all(r["scores"]["exact_match"] is False for r in text_hyphen)


def test_icd10cm_query_filters_7th_char_and_tables(built_test_client: KnowledgeDBClient) -> None:
    # Placeholder node T39.1X must not appear in vector index
    stats = built_test_client.icd10cm.stats()
    assert stats["total_diag_nodes"] == 9
    assert stats["placeholder_nodes"] == 1
    assert stats["indexed_nodes"] == 8
    assert stats["billable_codes"] == 9  # E11.9, Q87.19, U07.1 + S02.0*3 + T39.1X1*3

    # Exact dotless & 7th-char code queries resolve cleanly
    dotless_hits = built_test_client.query_icd10cm("E119", k=2)
    assert dotless_hits[0]["code"] == "E11.9"
    assert dotless_hits[0]["scores"]["exact_match"] is True

    seven_chr_hits = built_test_client.query_icd10cm("S02.0XXA", k=2)
    assert seven_chr_hits[0]["code"] == "S02.0"
    assert seven_chr_hits[0]["matched_billable"]["billable_code"] == "S02.0XXA"
    assert seven_chr_hits[0]["matched_billable"]["seventh_char"] == "A"

    # Index eponym and drug table enrichment surface Q87.19 and T39.1X1
    aarskog = built_test_client.query_icd10cm("Aarskog syndrome", k=2)
    assert aarskog[0]["code"] == "Q87.19"

    acet = built_test_client.query_icd10cm("Acetaminophen", k=3)
    assert any(r["code"] == "T39.1X1" for r in acet)

    # Chapter & billable_only filters
    headers_only = built_test_client.query_icd10cm("diabetes",
                                                   k=5,
                                                   chapter="4",
                                                   billable_only=False)
    assert [r["code"] for r in headers_only] == ["E11"]

    # Inspection with 7th-char resolution, SNOMED cross-map, hierarchy, conversion & tables
    info = built_test_client.icd10cm.get_code("E11.9")
    assert info is not None
    assert "Adult-onset diabetes NOS" in info["notes"]["inclusionTerm"]
    assert info["snomed_mappings"][0]["concept_id"] == "44054006"

    info_7th = built_test_client.icd10cm.get_code("T39.1X1A")
    assert info_7th is not None
    assert info_7th["code"] == "T39.1X1"
    assert info_7th["matched_billable"]["billable_code"] == "T39.1X1A"

    hier = built_test_client.icd10cm.get_hierarchy("T39.1", direction="descendants")
    assert hier is not None
    assert [d["code"] for d in hier["descendants"]] == ["T39.1X", "T39.1X1"]

    conv = built_test_client.icd10cm.lookup_conversion("U07.1")
    assert conv["as_current"][0]["effective_date"] == "2020-04-01"
    assert conv["as_current"][0]["previous_codes"] == "B97.29"

    drugs = built_test_client.icd10cm.search_drugs("Acetaminophen")
    assert drugs[0]["poisoning_accidental"] == "T39.1X1"

    neos = built_test_client.icd10cm.search_neoplasms("abdomen")
    assert neos[0]["malignant_primary"] == "C76.2"


def test_icd10pcs_query_filters_range_and_addenda(built_test_client: KnowledgeDBClient) -> None:
    stats = built_test_client.icd10pcs.stats()
    assert stats["headers"] == 5
    assert stats["valid_codes"] == 7
    assert stats["total_records"] == 12
    assert stats["addenda_rows"] == 3
    assert stats["vectors"] == 12

    exact_hits = built_test_client.query_icd10pcs("0DTJ0ZZ", k=2)
    assert exact_hits[0]["code"] == "0DTJ0ZZ"
    assert exact_hits[0]["is_billable"] is True

    app_open = built_test_client.query_icd10pcs("Resection of Appendix", approach="Open", k=3)
    assert app_open[0]["code"] == "0DTJ0ZZ"
    assert {r["code"] for r in app_open} == {"0DTJ0ZZ", "021009W"}
    assert all(r["approach_code"] == "0" for r in app_open)

    hdr_only = built_test_client.query_icd10pcs("Heart and Great Vessels", billable_only=False, k=5)
    assert hdr_only
    assert all(not r["is_billable"] for r in hdr_only)

    nt_hits = built_test_client.query_icd10pcs("Lithotripsy",
                                               section="X",
                                               new_tech_group=12,
                                               is_addendum=True,
                                               k=3)
    assert [r["code"] for r in nt_hits] == ["X2F63QC"]

    info = built_test_client.icd10pcs.get_code("02703Z7")
    assert info is not None
    assert info["is_addendum"] is True
    assert info["axes"]["approach"] == "3"
    assert info["table_header"]["table_code"] == "027"

    hier = built_test_client.icd10pcs.get_hierarchy("027", direction="both")
    assert hier is not None
    assert hier["total_descendants"] == 2
    assert [d["code"] for d in hier["descendants"]] == ["027034Z", "02703Z7"]

    rng = built_test_client.icd10pcs.lookup_range("0210", "0270")
    assert rng is not None
    assert [r["code"] for r in rng["results"]] == ["021009W", "027034Z", "02703Z7"]

    adds = built_test_client.icd10pcs.list_addenda(section="X")
    assert adds["count"] == 2
    assert {r["code"] for r in adds["results"]} == {"X2F", "X2F63QC"}


def test_fastapi_endpoints(built_test_client: KnowledgeDBClient) -> None:
    app = create_app(client=built_test_client)
    with TestClient(app) as tc:
        health = tc.get("/health")
        assert health.status_code == 200
        assert health.json()["snomed_ready"] is True
        assert health.json()["loinc_ready"] is True
        assert health.json()["icd10cm_ready"] is True
        assert health.json()["icd10pcs_ready"] is True

        r1 = tc.post("/snomed/query", json={"text": "44054006", "k": 2})
        assert r1.status_code == 200
        assert r1.json()["reranked"] is False
        assert r1.json()["results"][0]["code"] == "44054006"

        r_rerank = tc.post("/snomed/query", json={"text": "diabetes", "k": 2, "rerank": True})
        assert r_rerank.status_code == 200
        assert r_rerank.json()["reranked"] is True
        assert r_rerank.json()["results"][0]["scores"]["rerank"] is not None

        r2 = tc.post("/api/v1/loinc/query", json={"text": "糖化血紅蛋白", "k": 2, "rerank": False})
        assert r2.status_code == 200
        assert r2.json()["results"][0]["code"] == "4548-4"

        stats = tc.get("/api/v1/stats")
        assert stats.status_code == 200
        assert stats.json()["snomed"]["active_concepts_indexed"] == 6
        assert stats.json()["loinc"]["total_terms"] == 4
        assert stats.json()["icd10cm"]["indexed_nodes"] == 8
        assert stats.json()["icd10pcs"]["total_records"] == 12

        r3 = tc.post("/icd10cm/query", json={"text": "E11.9", "k": 2})
        assert r3.status_code == 200
        assert r3.json()["terminology"] == "ICD-10-CM"
        assert r3.json()["results"][0]["code"] == "E11.9"

        r4 = tc.post("/icd10pcs/query", json={"text": "0DTJ0ZZ", "k": 2})
        assert r4.status_code == 200
        assert r4.json()["terminology"] == "ICD-10-PCS"
        assert r4.json()["results"][0]["code"] == "0DTJ0ZZ"

        assert tc.get("/api/v1/snomed/concepts/44054006").status_code == 200
        assert tc.get("/api/v1/snomed/concepts/44054006/hierarchy").status_code == 200
        assert tc.get("/api/v1/snomed/maps/icd10/E11.9").json()["count"] == 1
        assert tc.get("/api/v1/snomed/concepts/999999999").status_code == 404
        assert tc.get("/api/v1/loinc/codes/4548-4").status_code == 200
        assert tc.get("/api/v1/loinc/panels/58410-2").json()["members"][0]["loinc"] == "718-7"
        assert tc.get("/api/v1/loinc/maps/snomed/44054006").json()["count"] == 1
        assert tc.get("/api/v1/loinc/codes/0000-0").status_code == 404
        assert tc.get("/api/v1/icd10cm/codes/S02.0XXA").status_code == 200
        assert tc.get("/api/v1/icd10cm/codes/E11/hierarchy").status_code == 200
        assert tc.get("/api/v1/icd10cm/conversion/U07.1").json(
        )["as_current"][0]["previous_codes"] == "B97.29"
        assert tc.get("/api/v1/icd10cm/drugs?q=Acetaminophen").json()["count"] == 1
        assert tc.get("/api/v1/icd10cm/neoplasms?q=abdomen").json()["count"] == 1
        assert tc.get("/api/v1/icd10cm/codes/Z99.999").status_code == 404
        assert tc.get("/api/v1/icd10pcs/codes/02703Z7").status_code == 200
        assert tc.get("/api/v1/icd10pcs/codes/027/hierarchy").json()["total_descendants"] == 2
        assert tc.get("/api/v1/icd10pcs/range?start=0210&end=0270").json()["count"] == 3
        assert tc.get("/api/v1/icd10pcs/addenda?section=0").json()["count"] == 1
        assert tc.get("/api/v1/icd10pcs/codes/ZZZZZZZ").status_code == 404
        assert tc.post("/snomed/query", json={"text": "   ", "k": 5}).status_code == 422
        assert tc.post("/snomed/query", json={"text": "diabetes", "k": 0}).status_code == 422
        assert tc.post("/icd10cm/query", json={"text": "   ", "k": 5}).status_code == 422
        assert tc.post("/icd10pcs/query", json={"text": "   ", "k": 5}).status_code == 422


def test_cpu_benchmark_runner(built_test_client: KnowledgeDBClient) -> None:
    import sys

    scripts_dir = str(pathlib.Path(__file__).resolve().parent.parent / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from benchmark_cpu import run_cpu_benchmark

    cases = {
        "snomed": [{
            "id": "sct_dm2",
            "lang": "en",
            "query": "Type 2 diabetes mellitus",
            "expected_any": ["44054006"],
        }],
        "loinc": [{
            "id": "loinc_hba1c",
            "lang": "zh-TW",
            "query": "糖化血紅蛋白",
            "expected_any": ["4548-4"],
        }],
        "icd10cm": [{
            "id": "icd10cm_dm2",
            "lang": "en",
            "query": "Type 2 diabetes mellitus without complications",
            "expected_any": ["E11.9"],
        }],
        "icd10pcs": [{
            "id": "icd10pcs_appendectomy",
            "lang": "en",
            "query": "Resection of Appendix Open Approach",
            "expected_any": ["0DTJ0ZZ"],
        }],
    }
    report = run_cpu_benchmark(
        built_test_client,
        cases,
        targets=("snomed", "loinc", "icd10cm", "icd10pcs"),
        modes=(False, True),
        k=3,
        warmup_queries=1,
        repeat=1,
        verbose=False,
    )
    assert "system" in report
    assert "load_times_ms" in report
    for mode_key in ("no_rerank", "rerank"):
        assert mode_key in report["results"]
        for domain in ("snomed", "loinc", "icd10cm", "icd10pcs"):
            stats = report["results"][mode_key][domain]
            assert stats["unique_queries"] == 1
            assert stats["measured_runs"] == 1
            assert stats["recall@1"] == 1.0
            assert stats["qps"] > 0
            for stage in ("total", "embed", "retrieval", "rerank"):
                assert set(stats["latency_ms"][stage].keys()) == {
                    "min",
                    "mean",
                    "p50",
                    "p95",
                    "max",
                }


def test_embedder_factory_and_configs() -> None:
    from knowledge_db.config import DEFAULT_RERANK, EMBED_MODEL_ID
    from knowledge_db.embeddings import (
        GteMultilingualEmbedder,
        MultilingualE5Embedder,
        PubMedBertEmbedder,
        Qwen3Embedder,
        create_embedder,
    )

    assert DEFAULT_RERANK is False
    assert EMBED_DIM == 768
    assert EMBED_MODEL_ID == "Alibaba-NLP/gte-multilingual-base"

    cpu_emb = create_embedder(device="cpu")
    assert isinstance(cpu_emb, GteMultilingualEmbedder)
    assert cpu_emb.backend == "onnx"
    assert cpu_emb.dim == 768

    e5_emb = create_embedder(model_id="intfloat/multilingual-e5-small", device="cpu")
    assert isinstance(e5_emb, MultilingualE5Embedder)
    assert e5_emb.backend == "onnx"
    assert e5_emb.format_query("第二型糖尿病") == "query: 第二型糖尿病"
    assert e5_emb.format_query("query: already prefixed") == "query: already prefixed"
    assert e5_emb.format_passage("Diabetes mellitus") == "passage: Diabetes mellitus"

    qwen_emb = create_embedder(model_id="Qwen/Qwen3-Embedding-0.6B", device="cpu")
    assert isinstance(qwen_emb, Qwen3Embedder)
    assert qwen_emb.dim == 1024

    pubmed_emb = create_embedder(model_id="NeuML/pubmedbert-base-embeddings", device="cpu")
    assert isinstance(pubmed_emb, PubMedBertEmbedder)
    assert pubmed_emb.backend == "torch"
    assert pubmed_emb.pooling == "mean"
    assert pubmed_emb.dim == 768


def test_multi_model_usearch_dbs_and_api_selection(tmp_path: pathlib.Path) -> None:
    from knowledge_db.config import discover_vector_dbs

    class ConfigurableFakeEmbedder:

        def __init__(self, model_id: str, dim: int) -> None:
            self.model_id = model_id
            self.dim = dim

        def encode(
            self,
            texts,
            batch_size=64,
            sort_by_length=True,
            return_dtype=np.float16,
        ):
            vecs = np.zeros((len(texts), self.dim), dtype=np.float32)
            for i, text in enumerate(texts):
                low = text.lower()
                for j, ch in enumerate(low):
                    vecs[i, (ord(ch) + j) % self.dim] += 1.0
                norm = np.linalg.norm(vecs[i])
                if norm > 0:
                    vecs[i] /= norm
            return vecs.astype(return_dtype)

        def encode_query(self, query: str, instruction: str = "") -> np.ndarray:
            del instruction
            return self.encode([query], return_dtype=np.float32)[0]

    snomed_raw = _write_snomed_fixture(tmp_path / "snomed_raw")
    loinc_raw = _write_loinc_fixture(tmp_path / "loinc_raw")
    icd10cm_raw = _write_icd10cm_fixture(tmp_path / "icd10cm_raw")
    icd10pcs_raw = _write_icd10pcs_fixture(tmp_path / "icd10pcs_raw")
    snomed_db_dir = tmp_path / "snomed_db"
    loinc_db_dir = tmp_path / "loinc_db"
    icd10cm_db_dir = tmp_path / "icd10cm_db"
    icd10pcs_db_dir = tmp_path / "icd10pcs_db"
    snomed_db_dir.mkdir(parents=True, exist_ok=True)
    loinc_db_dir.mkdir(parents=True, exist_ok=True)
    icd10cm_db_dir.mkdir(parents=True, exist_ok=True)
    icd10pcs_db_dir.mkdir(parents=True, exist_ok=True)

    snomed_sqlite = snomed_db_dir / "snomed_20230131.sqlite"
    loinc_sqlite = loinc_db_dir / "loinc_2.83.sqlite"
    icd10cm_sqlite = icd10cm_db_dir / "icd10cm_2027.sqlite"
    icd10pcs_sqlite = icd10pcs_db_dir / "icd10pcs_2027.sqlite"
    build_snomed_sqlite(data_dir=snomed_raw, sqlite_path=snomed_sqlite)
    build_loinc_sqlite(data_dir=loinc_raw, sqlite_path=loinc_sqlite)
    build_icd10cm_sqlite(data_dir=icd10cm_raw, sqlite_path=icd10cm_sqlite)
    build_icd10pcs_sqlite(data_dir=icd10pcs_raw, sqlite_path=icd10pcs_sqlite)

    emb_a = ConfigurableFakeEmbedder("org/model-a", dim=64)
    emb_b = ConfigurableFakeEmbedder("org/model-b", dim=128)
    embedders = {"org/model-a": emb_a, "org/model-b": emb_b}

    for emb in (emb_a, emb_b):
        build_snomed_vectors(sqlite_path=snomed_sqlite, embedder=emb)
        build_loinc_vectors(sqlite_path=loinc_sqlite, embedder=emb)
        build_icd10cm_vectors(sqlite_path=icd10cm_sqlite, embedder=emb)
        build_icd10pcs_vectors(sqlite_path=icd10pcs_sqlite, embedder=emb)

    snomed_models = discover_vector_dbs("snomed", db_dir=snomed_db_dir)
    loinc_models = discover_vector_dbs("loinc", db_dir=loinc_db_dir)
    icd10cm_models = discover_vector_dbs("icd10cm", db_dir=icd10cm_db_dir)
    icd10pcs_models = discover_vector_dbs("icd10pcs", db_dir=icd10pcs_db_dir)
    assert {
        m["model_id"]: m["ndim"] for m in snomed_models
    } == {
        "org/model-a": 64,
        "org/model-b": 128,
    }
    assert {
        m["model_id"]: m["ndim"] for m in loinc_models
    } == {
        "org/model-a": 64,
        "org/model-b": 128,
    }
    assert {
        m["model_id"]: m["ndim"] for m in icd10cm_models
    } == {
        "org/model-a": 64,
        "org/model-b": 128,
    }
    assert {
        m["model_id"]: m["ndim"] for m in icd10pcs_models
    } == {
        "org/model-a": 64,
        "org/model-b": 128,
    }

    client = KnowledgeDBClient(
        snomed_sqlite_path=snomed_sqlite,
        loinc_sqlite_path=loinc_sqlite,
        icd10cm_sqlite_path=icd10cm_sqlite,
        icd10pcs_sqlite_path=icd10pcs_sqlite,
        embed_model="org/model-a",
        embedder=emb_a,
        reranker=DeterministicFakeReranker(),
        embedder_factory=lambda m: embedders[m],
    )
    app = create_app(client=client)
    with TestClient(app) as tc:
        models_resp = tc.get("/api/v1/models")
        assert models_resp.status_code == 200
        assert models_resp.json()["default_embed_model"] == "org/model-a"
        assert len(models_resp.json()["snomed"]) == 2
        assert len(models_resp.json()["loinc"]) == 2
        assert len(models_resp.json()["icd10cm"]) == 2
        assert len(models_resp.json()["icd10pcs"]) == 2

        r_default = tc.post("/api/v1/snomed/query", json={"text": "diabetes", "k": 2})
        assert r_default.status_code == 200
        assert r_default.json()["embed_model"] == "org/model-a"
        assert r_default.json()["count"] >= 1

        r_b = tc.post(
            "/api/v1/snomed/query",
            json={
                "text": "diabetes",
                "k": 2,
                "embed_model": "org/model-b"
            },
        )
        assert r_b.status_code == 200
        assert r_b.json()["embed_model"] == "org/model-b"
        assert r_b.json()["count"] >= 1

        r_loinc_b = tc.post(
            "/api/v1/loinc/query",
            json={
                "text": "糖化血紅蛋白",
                "k": 2,
                "embed_model": "org/model-b"
            },
        )
        assert r_loinc_b.status_code == 200
        assert r_loinc_b.json()["embed_model"] == "org/model-b"
        assert r_loinc_b.json()["results"][0]["code"] == "4548-4"

        r_icd_b = tc.post(
            "/api/v1/icd10cm/query",
            json={
                "text": "COVID-19",
                "k": 2,
                "embed_model": "org/model-b"
            },
        )
        assert r_icd_b.status_code == 200
        assert r_icd_b.json()["embed_model"] == "org/model-b"
        assert r_icd_b.json()["results"][0]["code"] == "U07.1"

        r_pcs_b = tc.post(
            "/api/v1/icd10pcs/query",
            json={
                "text": "MRI of Brain",
                "k": 2,
                "embed_model": "org/model-b"
            },
        )
        assert r_pcs_b.status_code == 200
        assert r_pcs_b.json()["embed_model"] == "org/model-b"
        assert r_pcs_b.json()["results"][0]["code"] == "B030ZZZ"

        r_missing = tc.post(
            "/api/v1/snomed/query",
            json={
                "text": "diabetes",
                "k": 2,
                "embed_model": "org/nonexistent"
            },
        )
        assert r_missing.status_code == 404


def test_reranker_factory_and_logits() -> None:
    from knowledge_db.config import RERANK_MODEL_ID
    from knowledge_db.embeddings import (
        CrossEncoderReranker,
        Qwen3Reranker,
        _logits_to_probs,
        create_reranker,
    )

    assert RERANK_MODEL_ID == "Qwen/Qwen3-Reranker-0.6B"

    qwen_rr = create_reranker(model_id="Qwen/Qwen3-Reranker-0.6B", device="cpu")
    assert isinstance(qwen_rr, Qwen3Reranker)

    bge_rr = create_reranker(model_id="BAAI/bge-reranker-v2-m3", device="cpu")
    assert isinstance(bge_rr, CrossEncoderReranker)
    assert bge_rr.backend == "onnx"
    assert bge_rr.onnx_model_id == "onnx-community/bge-reranker-v2-m3-ONNX"
    assert bge_rr.onnx_file == "onnx/model_int8.onnx"

    jina_fp32 = create_reranker(
        model_id="jinaai/jina-reranker-v2-base-multilingual::onnx/model.onnx",
        device="cpu",
    )
    assert isinstance(jina_fp32, CrossEncoderReranker)
    assert jina_fp32.model_id == "jinaai/jina-reranker-v2-base-multilingual"
    assert jina_fp32.onnx_file == "onnx/model.onnx"

    probs_1d = _logits_to_probs(np.array([0.0, 2.0, -2.0], dtype=np.float32))
    assert abs(probs_1d[0] - 0.5) < 1e-6
    assert probs_1d[1] > 0.85
    assert probs_1d[2] < 0.15

    probs_2col = _logits_to_probs(np.array([[0.0, 0.0], [-1.0, 1.0]], dtype=np.float32))
    assert abs(probs_2col[0] - 0.5) < 1e-6
    assert probs_2col[1] > 0.85
