"""GPU/CPU wrappers for gte-multilingual-base (ONNX/PyTorch), multilingual-e5-small, and Qwen3-Embedding/Reranker."""

from __future__ import annotations

import os
import pathlib
import threading
from typing import Any, Sequence

from huggingface_hub import snapshot_download
import numpy as np
import torch
import torch.nn.functional as F
from transformers import (
    AutoModel,
    AutoModelForCausalLM,
    AutoModelForSequenceClassification,
    AutoTokenizer,
    XLMRobertaTokenizerFast,
)

from knowledge_db.config import (
    EMBED_MODEL_ID,
    MODELS_DIR,
    ONNX_EMBED_FILE,
    ONNX_EMBED_MODEL_ID,
    ONNX_RERANK_FILE,
    RERANK_MODEL_ID,
)

_RERANK_PREFIX = ('<|im_start|>system\nJudge whether the Document meets the requirements '
                  'based on the Query and the Instruct provided. Note that the answer can '
                  'only be "yes" or "no".<|im_end|>\n<|im_start|>user\n')
_RERANK_SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"


def resolve_device(device: str | None = None) -> torch.device:
    if device:
        return torch.device(device)
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


def resolve_dtype(device: torch.device) -> torch.dtype:
    # RTX 2080 (Turing) supports FP16 tensor cores; CPU stays FP32.
    if device.type == "cuda":
        return torch.float16
    return torch.float32


def configure_hf_ssl_verification(verify: bool = True) -> None:
    """Configure Hugging Face Hub HTTP clients to verify or ignore SSL certificates."""
    import huggingface_hub
    import huggingface_hub.constants as hf_constants
    from huggingface_hub.utils._http import (
        async_hf_request_event_hook,
        async_hf_response_event_hook,
        default_async_client_factory,
        default_client_factory,
        hf_request_event_hook,
        httpx2,
    )

    if verify:
        os.environ.pop("HF_HUB_DISABLE_XET", None)
        hf_constants.HF_HUB_DISABLE_XET = False
        huggingface_hub.set_client_factory(default_client_factory)
        huggingface_hub.set_async_client_factory(default_async_client_factory)
        return

    # Bypass hf_xet's Rust HTTP client, which does not use set_client_factory().
    os.environ["HF_HUB_DISABLE_XET"] = "1"
    hf_constants.HF_HUB_DISABLE_XET = True
    huggingface_hub.set_client_factory(lambda: httpx2.Client(
        event_hooks={"request": [hf_request_event_hook]},
        follow_redirects=True,
        timeout=None,
        verify=False,
    ))
    huggingface_hub.set_async_client_factory(lambda: httpx2.AsyncClient(
        event_hooks={
            "request": [async_hf_request_event_hook],
            "response": [async_hf_response_event_hook],
        },
        follow_redirects=True,
        timeout=None,
        verify=False,
    ))


def _last_token_pool(last_hidden_states: torch.Tensor,
                     attention_mask: torch.Tensor) -> torch.Tensor:
    left_padding = bool(attention_mask[:, -1].sum() == attention_mask.shape[0])
    if left_padding:
        return last_hidden_states[:, -1]
    sequence_lengths = attention_mask.sum(dim=1) - 1
    batch_size = last_hidden_states.shape[0]
    return last_hidden_states[
        torch.arange(batch_size, device=last_hidden_states.device),
        sequence_lengths,
    ]


def _pool_and_normalize_numpy(
    last_hidden: np.ndarray,
    attention_mask: np.ndarray,
    pooling: str,
    return_dtype: np.dtype,
) -> np.ndarray:
    hidden_f32 = last_hidden.astype(np.float32, copy=False)
    if hidden_f32.ndim == 2:
        pooled = hidden_f32
    elif pooling == "cls":
        pooled = hidden_f32[:, 0, :]
    else:
        mask = attention_mask[..., None].astype(np.float32)
        summed = (hidden_f32 * mask).sum(axis=1)
        denom = np.clip(mask.sum(axis=1), 1e-9, None)
        pooled = summed / denom
    norms = np.clip(np.linalg.norm(pooled, axis=-1, keepdims=True), 1e-12, None)
    return (pooled / norms).astype(return_dtype, copy=False)


def _iter_token_budget_batches(
    texts: Sequence[str],
    batch_size: int,
    max_length: int,
    max_tokens_per_batch: int,
    sort_by_length: bool,
):
    n = len(texts)
    order = (sorted(range(n), key=lambda i: len(texts[i])) if sort_by_length and n > 1 else list(
        range(n)))
    pos = 0
    while pos < n:
        batch_indices: list[int] = []
        est_max_tok = 1
        while pos < n and len(batch_indices) < batch_size:
            idx = order[pos]
            est_tok = min(max_length, max(16, (len(texts[idx]) + 1) // 2))
            next_max_tok = max(est_max_tok, est_tok)
            if (batch_indices and next_max_tok * (len(batch_indices) + 1) > max_tokens_per_batch):
                break
            batch_indices.append(idx)
            est_max_tok = next_max_tok
            pos += 1
        yield batch_indices


class _DualBackendEncoder:
    """Shared ONNX-on-CPU / FP16-PyTorch-on-GPU encoder base class."""

    dim: int = 768
    pooling: str = "cls"
    trust_remote_code: bool = False
    use_fast_xlmr_for_onnx: bool = True
    default_max_tokens_per_batch: int = 8192

    def __init__(
        self,
        model_id: str,
        cache_dir: pathlib.Path = MODELS_DIR,
        device: str | None = None,
        backend: str = "auto",
        onnx_model_id: str | None = None,
        onnx_file: str = ONNX_EMBED_FILE,
        num_threads: int | None = None,
        max_length: int = 512,
    ) -> None:
        self.model_id = model_id
        self.onnx_model_id = onnx_model_id or model_id
        self.cache_dir = cache_dir
        self.device = resolve_device(device)
        eff_backend = (os.environ.get("KNOWLEDGE_DB_EMBED_BACKEND", "auto")
                       if backend == "auto" else backend).lower()
        if eff_backend == "auto":
            eff_backend = "onnx" if self.device.type == "cpu" else "torch"
        if eff_backend not in {"onnx", "torch"}:
            raise ValueError(f"Unsupported embedder backend: {eff_backend}")
        self.backend = eff_backend
        self.dtype: object = ("onnx-fp32" if self.backend == "onnx" else resolve_dtype(self.device))
        self.onnx_file = onnx_file
        self.num_threads = (num_threads if num_threads and num_threads > 0 else min(
            4,
            os.cpu_count() or 4))
        self.max_length = max_length
        self._tokenizer = None
        self._model = None
        self._ort_session = None
        self._ort_input_names: set[str] = set()
        self._ort_empty_float_inputs: dict[str, tuple[int, ...]] = {}
        self._ort_output_name: str = "last_hidden_state"
        self._lock = threading.Lock()

    def load(self) -> None:
        with self._lock:
            if self._ort_session is not None or self._model is not None:
                return
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            if self.backend == "onnx":
                self._load_onnx()
            else:
                self._load_torch()

    def _load_onnx(self) -> None:
        import onnxruntime as ort

        model_path = pathlib.Path(self.onnx_model_id)
        snap_dir: pathlib.Path | None = None
        if model_path.exists():
            snap_dir = model_path
        else:
            for local_only in (True, False):
                try:
                    resolved = pathlib.Path(
                        snapshot_download(
                            repo_id=self.onnx_model_id,
                            cache_dir=str(self.cache_dir),
                            allow_patterns=[
                                "*.json",
                                "*.txt",
                                "*.model",
                                "sentencepiece*",
                                self.onnx_file,
                                f"{self.onnx_file}_data",
                            ],
                            local_files_only=local_only,
                        ))
                    if (not (resolved / self.onnx_file).exists() or
                            not (resolved / "tokenizer_config.json").exists()):
                        raise OSError(f"Incomplete ONNX snapshot in {resolved}")
                    snap_dir = resolved
                    break
                except OSError:
                    if not local_only:
                        raise

        assert snap_dir is not None
        if self.use_fast_xlmr_for_onnx and (snap_dir / "tokenizer.json").exists():
            self._tokenizer = XLMRobertaTokenizerFast.from_pretrained(str(snap_dir),
                                                                      padding_side="right",
                                                                      local_files_only=True)
        else:
            self._tokenizer = AutoTokenizer.from_pretrained(
                str(snap_dir),
                padding_side="right",
                local_files_only=True,
                trust_remote_code=self.trust_remote_code,
            )
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.intra_op_num_threads = self.num_threads
        opts.inter_op_num_threads = 1
        self._ort_session = ort.InferenceSession(
            str(snap_dir / self.onnx_file),
            opts,
            providers=["CPUExecutionProvider"],
        )
        self._ort_input_names = {i.name for i in self._ort_session.get_inputs()}
        self._ort_empty_float_inputs = {}
        for inp in self._ort_session.get_inputs():
            if inp.name in {"image_features", "video_features", "audio_features"}:
                feat_dim = inp.shape[1] if len(inp.shape) > 1 and isinstance(inp.shape[1],
                                                                             int) else 512
                self._ort_empty_float_inputs[inp.name] = (0, feat_dim)
        out_names = [o.name for o in self._ort_session.get_outputs()]
        self._ort_output_name = ("last_hidden_state"
                                 if "last_hidden_state" in out_names else out_names[0])

    def _load_torch(self) -> None:
        for local_only in (True, False):
            try:
                self._tokenizer = AutoTokenizer.from_pretrained(
                    self.model_id,
                    padding_side="right",
                    cache_dir=str(self.cache_dir),
                    local_files_only=local_only,
                    trust_remote_code=self.trust_remote_code,
                )
                self._model = AutoModel.from_pretrained(
                    self.model_id,
                    dtype=self.dtype,
                    cache_dir=str(self.cache_dir),
                    local_files_only=local_only,
                    trust_remote_code=self.trust_remote_code,
                ).to(self.device)
                break
            except OSError:
                if not local_only:
                    raise
        assert self._model is not None
        self._model.eval()

    def encode(
        self,
        texts: Sequence[str],
        batch_size: int = 64,
        max_length: int | None = None,
        max_tokens_per_batch: int | None = None,
        sort_by_length: bool = True,
        return_dtype: np.dtype = np.float16,
        prefix: str | None = None,
    ) -> np.ndarray:
        """Encode texts into L2-normalized embeddings preserving input order."""
        if not texts:
            return np.empty((0, self.dim), dtype=return_dtype)
        self.load()
        assert self._tokenizer is not None

        prepared = ([t if t.startswith(prefix) else f"{prefix}{t}" for t in texts]
                    if prefix else list(texts))
        eff_max_len = max_length or self.max_length
        eff_token_budget = max_tokens_per_batch or self.default_max_tokens_per_batch
        n = len(prepared)
        out: np.ndarray | None = None

        with self._lock:
            for batch_indices in _iter_token_budget_batches(prepared, batch_size, eff_max_len,
                                                            eff_token_budget, sort_by_length):
                batch_texts = [prepared[i] for i in batch_indices]
                if self._ort_session is not None:
                    encoded_np = self._tokenizer(
                        batch_texts,
                        padding=True,
                        truncation=True,
                        max_length=eff_max_len,
                        return_tensors="np",
                    )
                    feed = {
                        k: v.astype(np.int64, copy=False)
                        for k, v in encoded_np.items()
                        if k in self._ort_input_names
                    }
                    if ("token_type_ids" in self._ort_input_names and "token_type_ids" not in feed):
                        feed["token_type_ids"] = np.zeros_like(feed["input_ids"], dtype=np.int64)
                    for name, shape in self._ort_empty_float_inputs.items():
                        if name not in feed:
                            feed[name] = np.empty(shape, dtype=np.float32)
                    last_hidden = self._ort_session.run([self._ort_output_name], feed)[0]
                    vecs = _pool_and_normalize_numpy(
                        last_hidden,
                        encoded_np["attention_mask"],
                        self.pooling,
                        return_dtype,
                    )
                else:
                    assert self._model is not None
                    encoded_pt = self._tokenizer(
                        batch_texts,
                        padding=True,
                        truncation=True,
                        max_length=eff_max_len,
                        return_tensors="pt",
                    )
                    encoded_pt = {k: v.to(self.device) for k, v in encoded_pt.items()}
                    with torch.inference_mode():
                        outputs = self._model(**encoded_pt)
                        hidden_f32 = outputs.last_hidden_state.float()
                        if self.pooling == "cls":
                            pooled = hidden_f32[:, 0, :]
                        else:
                            mask = encoded_pt["attention_mask"].unsqueeze(-1).float()
                            denom = mask.sum(dim=1).clamp(min=1e-9)
                            pooled = (hidden_f32 * mask).sum(dim=1) / denom
                        normed = F.normalize(pooled, p=2, dim=1)
                        vecs = normed.cpu().numpy().astype(return_dtype, copy=False)

                if out is None:
                    out = np.empty((n, vecs.shape[1]), dtype=return_dtype)
                out[batch_indices] = vecs

        assert out is not None
        return out


class GteMultilingualEmbedder(_DualBackendEncoder):
    """Alibaba-NLP/gte-multilingual-base (768-d, CLS pooling, ONNX CPU / FP16 GPU)."""

    dim: int = 768
    pooling: str = "cls"
    trust_remote_code: bool = True
    use_fast_xlmr_for_onnx: bool = True
    default_max_tokens_per_batch: int = 8192

    def __init__(
        self,
        model_id: str = EMBED_MODEL_ID,
        cache_dir: pathlib.Path = MODELS_DIR,
        device: str | None = None,
        backend: str = "auto",
        onnx_model_id: str | None = None,
        onnx_file: str = ONNX_EMBED_FILE,
        num_threads: int | None = None,
        max_length: int = 512,
    ) -> None:
        eff_onnx_id = onnx_model_id or (ONNX_EMBED_MODEL_ID
                                        if model_id == EMBED_MODEL_ID else model_id)
        super().__init__(
            model_id=model_id,
            cache_dir=cache_dir,
            device=device,
            backend=backend,
            onnx_model_id=eff_onnx_id,
            onnx_file=onnx_file,
            num_threads=num_threads,
            max_length=max_length,
        )

    def encode_query(self, query: str, instruction: str = "") -> np.ndarray:
        del instruction  # GTE-multilingual-base does not use instruction prefixes
        return self.encode(
            [query],
            batch_size=1,
            max_length=min(256, self.max_length),
            sort_by_length=False,
            return_dtype=np.float32,
        )[0]


class MultilingualE5Embedder(_DualBackendEncoder):
    """intfloat/multilingual-e5-small (384-d, mean pooling, query:/passage: prefixes)."""

    dim: int = 384
    pooling: str = "mean"
    trust_remote_code: bool = False
    use_fast_xlmr_for_onnx: bool = False
    default_max_tokens_per_batch: int = 16384

    def __init__(
        self,
        model_id: str = "intfloat/multilingual-e5-small",
        cache_dir: pathlib.Path = MODELS_DIR,
        device: str | None = None,
        backend: str = "auto",
        onnx_file: str = "onnx/model.onnx",
        num_threads: int | None = None,
        max_length: int = 512,
    ) -> None:
        super().__init__(
            model_id=model_id,
            cache_dir=cache_dir,
            device=device,
            backend=backend,
            onnx_model_id=model_id,
            onnx_file=onnx_file,
            num_threads=num_threads,
            max_length=max_length,
        )

    @staticmethod
    def format_query(query: str) -> str:
        return query if query.startswith("query: ") else f"query: {query}"

    @staticmethod
    def format_passage(passage: str) -> str:
        return passage if passage.startswith("passage: ") else f"passage: {passage}"

    def encode_passages(
        self,
        texts: Sequence[str],
        batch_size: int = 96,
        max_length: int | None = None,
        max_tokens_per_batch: int = 16384,
        sort_by_length: bool = True,
        return_dtype: np.dtype = np.float16,
    ) -> np.ndarray:
        """Encode passages/documents with E5 'passage: ' prefix."""
        return self.encode(
            texts,
            batch_size=batch_size,
            max_length=max_length,
            max_tokens_per_batch=max_tokens_per_batch,
            sort_by_length=sort_by_length,
            return_dtype=return_dtype,
            prefix="passage: ",
        )

    def encode_query(self, query: str, instruction: str = "") -> np.ndarray:
        del instruction
        return self.encode(
            [self.format_query(query)],
            batch_size=1,
            max_length=min(256, self.max_length),
            sort_by_length=False,
            return_dtype=np.float32,
        )[0]


class PubMedBertEmbedder(_DualBackendEncoder):
    """English-only PubMedBERT medical embedding model (768-d, mean pooling, PyTorch CPU/GPU)."""

    dim: int = 768
    pooling: str = "mean"
    trust_remote_code: bool = False
    use_fast_xlmr_for_onnx: bool = False
    default_max_tokens_per_batch: int = 16384

    def __init__(
        self,
        model_id: str = "NeuML/pubmedbert-base-embeddings",
        cache_dir: pathlib.Path = MODELS_DIR,
        device: str | None = None,
        backend: str = "torch",
        onnx_model_id: str | None = None,
        onnx_file: str = "onnx/model.onnx",
        num_threads: int | None = None,
        max_length: int = 512,
    ) -> None:
        eff_backend = "torch" if (backend == "auto" and onnx_model_id is None) else backend
        super().__init__(
            model_id=model_id,
            cache_dir=cache_dir,
            device=device,
            backend=eff_backend,
            onnx_model_id=onnx_model_id or model_id,
            onnx_file=onnx_file,
            num_threads=num_threads,
            max_length=max_length,
        )

    def encode_query(self, query: str, instruction: str = "") -> np.ndarray:
        del instruction  # PubMedBERT does not use instruction prefixes
        return self.encode(
            [query],
            batch_size=1,
            max_length=min(256, self.max_length),
            sort_by_length=False,
            return_dtype=np.float32,
        )[0]


class Qwen3Embedder:
    """Lazy-loadable wrapper around Qwen/Qwen3-Embedding-0.6B."""

    dim: int = 1024

    def __init__(
        self,
        model_id: str = "Qwen/Qwen3-Embedding-0.6B",
        cache_dir: pathlib.Path = MODELS_DIR,
        device: str | None = None,
        max_length: int = 512,
    ) -> None:
        self.model_id = model_id
        self.cache_dir = cache_dir
        self.device = resolve_device(device)
        self.dtype = resolve_dtype(self.device)
        self.max_length = max_length
        self._tokenizer = None
        self._model = None
        self._lock = threading.Lock()

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            for local_only in (True, False):
                try:
                    self._tokenizer = AutoTokenizer.from_pretrained(
                        self.model_id,
                        padding_side="left",
                        cache_dir=str(self.cache_dir),
                        local_files_only=local_only,
                    )
                    self._model = AutoModel.from_pretrained(
                        self.model_id,
                        dtype=self.dtype,
                        cache_dir=str(self.cache_dir),
                        local_files_only=local_only,
                    ).to(self.device)
                    break
                except OSError:
                    if not local_only:
                        raise
            assert self._model is not None
            self._model.eval()

    @staticmethod
    def format_query(instruction: str, query: str) -> str:
        return f"Instruct: {instruction}\nQuery:{query}"

    @torch.inference_mode()
    def encode(
        self,
        texts: Sequence[str],
        batch_size: int = 96,
        max_length: int | None = None,
        max_tokens_per_batch: int = 16384,
        sort_by_length: bool = True,
        return_dtype: np.dtype = np.float16,
    ) -> np.ndarray:
        """Encode texts into L2-normalized embeddings preserving input order."""
        if not texts:
            return np.empty((0, 1024), dtype=return_dtype)
        self.load()
        assert self._tokenizer is not None and self._model is not None

        eff_max_len = max_length or self.max_length
        n = len(texts)
        out: np.ndarray | None = None
        with self._lock:
            for batch_indices in _iter_token_budget_batches(texts, batch_size, eff_max_len,
                                                            max_tokens_per_batch, sort_by_length):
                batch_texts = [texts[i] for i in batch_indices]
                encoded = self._tokenizer(
                    batch_texts,
                    padding=True,
                    truncation=True,
                    max_length=eff_max_len,
                    return_tensors="pt",
                )
                encoded = {k: v.to(self.device) for k, v in encoded.items()}
                outputs = self._model(**encoded, use_cache=False)
                pooled = _last_token_pool(outputs.last_hidden_state, encoded["attention_mask"])
                normed = F.normalize(pooled.float(), p=2, dim=1)
                vecs = normed.cpu().numpy().astype(return_dtype, copy=False)
                if out is None:
                    out = np.empty((n, vecs.shape[1]), dtype=return_dtype)
                out[batch_indices] = vecs

        assert out is not None
        return out

    def encode_query(self, query: str, instruction: str) -> np.ndarray:
        prompt = self.format_query(instruction, query)
        return self.encode(
            [prompt],
            batch_size=1,
            max_length=256,
            sort_by_length=False,
            return_dtype=np.float32,
        )[0]


class EmbeddingGemma2Embedder(_DualBackendEncoder):
    """google/embeddinggemma-2 text-only encoder (768-d, mean pooling, ONNX CPU / FP32 GPU)."""

    dim: int = 768
    pooling: str = "mean"
    trust_remote_code: bool = False
    use_fast_xlmr_for_onnx: bool = False
    default_max_tokens_per_batch: int = 8192

    QUERY_PREFIX = "task: search result | query: "
    DOCUMENT_PREFIX = "title: none | text: "

    def __init__(
        self,
        model_id: str = "google/embeddinggemma-2",
        cache_dir: pathlib.Path = MODELS_DIR,
        device: str | None = None,
        backend: str = "auto",
        onnx_model_id: str | None = None,
        onnx_file: str = "onnx/model.onnx",
        num_threads: int | None = None,
        max_length: int = 512,
    ) -> None:
        eff_onnx_id = onnx_model_id or ("onnx-community/embeddinggemma-2-ONNX"
                                        if model_id == "google/embeddinggemma-2" else model_id)
        super().__init__(
            model_id=model_id,
            cache_dir=cache_dir,
            device=device,
            backend=backend,
            onnx_model_id=eff_onnx_id,
            onnx_file=onnx_file,
            num_threads=num_threads,
            max_length=max_length,
        )
        # EmbeddingGemma 2 activations overflow in float16; use float32 for PyTorch backend.
        if self.backend == "torch":
            self.dtype = torch.float32

    def _load_torch(self) -> None:
        from transformers import AutoConfig

        for local_only in (True, False):
            try:
                cfg = AutoConfig.from_pretrained(
                    self.model_id,
                    cache_dir=str(self.cache_dir),
                    local_files_only=local_only,
                )
                cfg.vision_config = None
                cfg.audio_config = None
                self._tokenizer = AutoTokenizer.from_pretrained(
                    self.model_id,
                    padding_side="right",
                    cache_dir=str(self.cache_dir),
                    local_files_only=local_only,
                )
                self._model = AutoModel.from_pretrained(
                    self.model_id,
                    config=cfg,
                    dtype=self.dtype,
                    cache_dir=str(self.cache_dir),
                    local_files_only=local_only,
                ).to(self.device)
                break
            except OSError:
                if not local_only:
                    raise
        assert self._model is not None
        self._model.eval()

    @classmethod
    def format_query(cls, query: str) -> str:
        return query if query.startswith(cls.QUERY_PREFIX) else f"{cls.QUERY_PREFIX}{query}"

    @classmethod
    def format_passage(cls, passage: str) -> str:
        return (passage
                if passage.startswith(cls.DOCUMENT_PREFIX) else f"{cls.DOCUMENT_PREFIX}{passage}")

    def encode_passages(
        self,
        texts: Sequence[str],
        batch_size: int = 96,
        max_length: int | None = None,
        max_tokens_per_batch: int = 8192,
        sort_by_length: bool = True,
        return_dtype: np.dtype = np.float16,
    ) -> np.ndarray:
        """Encode passages/documents with EmbeddingGemma 2 document prefix."""
        return self.encode(
            texts,
            batch_size=batch_size,
            max_length=max_length,
            max_tokens_per_batch=max_tokens_per_batch,
            sort_by_length=sort_by_length,
            return_dtype=return_dtype,
            prefix=self.DOCUMENT_PREFIX,
        )

    def encode_query(self, query: str, instruction: str = "") -> np.ndarray:
        del instruction
        return self.encode(
            [self.format_query(query)],
            batch_size=1,
            max_length=min(256, self.max_length),
            sort_by_length=False,
            return_dtype=np.float32,
        )[0]


DEFAULT_EMBEDDER_CLS = GteMultilingualEmbedder
EMBEDDER_MATCHERS: tuple[tuple[tuple[str, ...], type[Any], bool], ...] = (
    (("qwen",), Qwen3Embedder, False),
    (("e5",), MultilingualE5Embedder, True),
    (("pubmedbert", "biolord"), PubMedBertEmbedder, True),
    (("embeddinggemma",), EmbeddingGemma2Embedder, True),
)


def create_embedder(
    model_id: str = EMBED_MODEL_ID,
    cache_dir: pathlib.Path = MODELS_DIR,
    device: str | None = None,
    num_threads: int | None = None,
) -> (GteMultilingualEmbedder | MultilingualE5Embedder | PubMedBertEmbedder |
      EmbeddingGemma2Embedder | Qwen3Embedder):
    """Instantiate the configured embedding model."""
    low = model_id.lower()
    for keywords, embedder_cls, supports_num_threads in EMBEDDER_MATCHERS:
        if any(kw in low for kw in keywords):
            kwargs: dict[str, Any] = {
                "model_id": model_id,
                "cache_dir": cache_dir,
                "device": device,
            }
            if supports_num_threads:
                kwargs["num_threads"] = num_threads
            return embedder_cls(**kwargs)
    return DEFAULT_EMBEDDER_CLS(
        model_id=model_id,
        cache_dir=cache_dir,
        device=device,
        num_threads=num_threads,
    )


class Qwen3Reranker:
    """Lazy-loadable wrapper around Qwen/Qwen3-Reranker-0.6B."""

    def __init__(
        self,
        model_id: str = RERANK_MODEL_ID,
        cache_dir: pathlib.Path = MODELS_DIR,
        device: str | None = None,
        max_length: int = 1024,
    ) -> None:
        self.model_id = model_id
        self.cache_dir = cache_dir
        self.device = resolve_device(device)
        self.dtype = resolve_dtype(self.device)
        self.max_length = max_length
        self._tokenizer = None
        self._model = None
        self._token_false_id: int = -1
        self._token_true_id: int = -1
        self._prefix_tokens: list[int] = []
        self._suffix_tokens: list[int] = []
        self._lock = threading.Lock()

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            for local_only in (True, False):
                try:
                    self._tokenizer = AutoTokenizer.from_pretrained(
                        self.model_id,
                        padding_side="left",
                        cache_dir=str(self.cache_dir),
                        local_files_only=local_only,
                    )
                    self._model = AutoModelForCausalLM.from_pretrained(
                        self.model_id,
                        dtype=self.dtype,
                        cache_dir=str(self.cache_dir),
                        local_files_only=local_only,
                    ).to(self.device)
                    break
                except OSError:
                    if not local_only:
                        raise
            assert self._model is not None and self._tokenizer is not None
            self._model.eval()
            self._token_false_id = self._tokenizer.convert_tokens_to_ids("no")
            self._token_true_id = self._tokenizer.convert_tokens_to_ids("yes")
            self._prefix_tokens = self._tokenizer.encode(_RERANK_PREFIX, add_special_tokens=False)
            self._suffix_tokens = self._tokenizer.encode(_RERANK_SUFFIX, add_special_tokens=False)

    @torch.inference_mode()
    def score(
        self,
        query: str,
        documents: Sequence[str],
        instruction: str,
        batch_size: int = 16,
    ) -> list[float]:
        if not documents:
            return []
        self.load()
        assert self._tokenizer is not None and self._model is not None

        body_budget = (self.max_length - len(self._prefix_tokens) - len(self._suffix_tokens))
        scores: list[float] = []
        with self._lock:
            for start in range(0, len(documents), batch_size):
                batch_docs = documents[start:start + batch_size]
                pairs = [
                    f"<Instruct>: {instruction}\n<Query>: {query}\n<Document>: {doc}"
                    for doc in batch_docs
                ]
                token_lists = [
                    self._prefix_tokens + self._tokenizer.encode(
                        pair,
                        truncation=True,
                        max_length=body_budget,
                        add_special_tokens=False,
                    ) + self._suffix_tokens for pair in pairs
                ]
                padded = self._tokenizer.pad(
                    {"input_ids": token_lists},
                    padding=True,
                    return_tensors="pt",
                )
                padded = {k: v.to(self.device) for k, v in padded.items()}
                hidden = self._model.model(**padded, use_cache=False).last_hidden_state[:, -1, :]
                logits = self._model.lm_head(hidden)
                pair_logits = torch.stack(
                    [logits[:, self._token_false_id], logits[:, self._token_true_id]],
                    dim=1,
                ).float()
                probs = F.log_softmax(pair_logits, dim=1)[:, 1].exp().tolist()
                scores.extend(float(p) for p in probs)
        return scores


_CROSS_ENCODER_ONNX_SPECS: dict[str, tuple[str, str]] = {
    "alibaba-nlp/gte-multilingual-reranker-base": (
        "onnx-community/gte-multilingual-reranker-base",
        "onnx/model_int8.onnx",
    ),
    "jinaai/jina-reranker-v2-base-multilingual": (
        "jinaai/jina-reranker-v2-base-multilingual",
        "onnx/model_int8.onnx",
    ),
    "baai/bge-reranker-v2-m3": (
        "onnx-community/bge-reranker-v2-m3-ONNX",
        "onnx/model_int8.onnx",
    ),
    "cross-encoder/mmarco-mminilmv2-l12-h384-v1": (
        "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
        "onnx/model_quint8_avx2.onnx",
    ),
}


def _logits_to_probs(logits: np.ndarray) -> list[float]:
    arr = np.asarray(logits, dtype=np.float32)
    if arr.ndim == 1:
        return (1.0 / (1.0 + np.exp(-np.clip(arr, -60.0, 60.0)))).tolist()
    if arr.shape[-1] == 1:
        vec = arr[:, 0]
        return (1.0 / (1.0 + np.exp(-np.clip(vec, -60.0, 60.0)))).tolist()
    shifted = arr - np.max(arr, axis=-1, keepdims=True)
    exp_arr = np.exp(shifted)
    probs = exp_arr / np.sum(exp_arr, axis=-1, keepdims=True)
    return probs[:, 1].tolist()


class CrossEncoderReranker:
    """Dual-backend (ONNX Runtime CPU / PyTorch GPU-or-CPU) cross-encoder reranker."""

    def __init__(
        self,
        model_id: str = RERANK_MODEL_ID,
        cache_dir: pathlib.Path = MODELS_DIR,
        device: str | None = None,
        backend: str = "auto",
        onnx_model_id: str | None = None,
        onnx_file: str | None = None,
        num_threads: int | None = None,
        max_length: int = 512,
    ) -> None:
        raw_model_id = model_id
        parsed_onnx_file: str | None = None
        if "::" in model_id:
            raw_model_id, parsed_onnx_file = model_id.split("::", 1)

        self.model_id = raw_model_id
        spec = _CROSS_ENCODER_ONNX_SPECS.get(raw_model_id.lower())
        self.onnx_model_id = onnx_model_id or (spec[0] if spec else raw_model_id)
        self.onnx_file = (onnx_file or parsed_onnx_file or ONNX_RERANK_FILE or
                          (spec[1] if spec else "onnx/model.onnx"))
        self.cache_dir = cache_dir
        self.device = resolve_device(device)

        eff_backend = (os.environ.get("KNOWLEDGE_DB_RERANK_BACKEND", "auto")
                       if backend == "auto" else backend).lower()
        self._explicit_backend = eff_backend != "auto"
        if eff_backend == "auto":
            eff_backend = "onnx" if self.device.type == "cpu" else "torch"
        if eff_backend not in {"onnx", "torch"}:
            raise ValueError(f"Unsupported reranker backend: {eff_backend}")
        self.backend = eff_backend
        self.dtype: object = ("onnx" if self.backend == "onnx" else resolve_dtype(self.device))
        self.num_threads = (num_threads if num_threads and num_threads > 0 else min(
            4,
            os.cpu_count() or 4))
        self.max_length = max_length
        self._tokenizer = None
        self._model = None
        self._ort_session = None
        self._ort_input_names: set[str] = set()
        self._ort_output_name: str = "logits"
        self._lock = threading.Lock()

    def load(self) -> None:
        with self._lock:
            if self._ort_session is not None or self._model is not None:
                return
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            if self.backend == "onnx":
                try:
                    self._load_onnx()
                    return
                except Exception:
                    if self._explicit_backend:
                        raise
                    self.backend = "torch"
                    self.dtype = resolve_dtype(self.device)
            self._load_torch()

    def _load_onnx(self) -> None:
        import onnxruntime as ort

        model_path = pathlib.Path(self.onnx_model_id)
        snap_dir: pathlib.Path | None = None
        onnx_data_pattern = f"{self.onnx_file}*"
        if model_path.exists():
            snap_dir = model_path
        else:
            for local_only in (True, False):
                try:
                    resolved = pathlib.Path(
                        snapshot_download(
                            repo_id=self.onnx_model_id,
                            cache_dir=str(self.cache_dir),
                            allow_patterns=[
                                "*.json",
                                "*.txt",
                                "*.model",
                                "sentencepiece*",
                                self.onnx_file,
                                onnx_data_pattern,
                            ],
                            local_files_only=local_only,
                        ))
                    if (not (resolved / self.onnx_file).exists() or
                            not (resolved / "tokenizer_config.json").exists()):
                        raise OSError(f"Incomplete ONNX snapshot in {resolved}")
                    snap_dir = resolved
                    break
                except OSError:
                    if not local_only:
                        raise

        assert snap_dir is not None
        self._tokenizer = AutoTokenizer.from_pretrained(
            str(snap_dir),
            padding_side="right",
            local_files_only=True,
            trust_remote_code=True,
        )
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.intra_op_num_threads = self.num_threads
        opts.inter_op_num_threads = 1
        self._ort_session = ort.InferenceSession(
            str(snap_dir / self.onnx_file),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        self._ort_input_names = {inp.name for inp in self._ort_session.get_inputs()}
        outputs = self._ort_session.get_outputs()
        self._ort_output_name = outputs[0].name if outputs else "logits"

    def _load_torch(self) -> None:
        for local_only in (True, False):
            try:
                self._tokenizer = AutoTokenizer.from_pretrained(
                    self.model_id,
                    padding_side="right",
                    cache_dir=str(self.cache_dir),
                    local_files_only=local_only,
                    trust_remote_code=True,
                )
                self._model = AutoModelForSequenceClassification.from_pretrained(
                    self.model_id,
                    dtype=self.dtype,
                    cache_dir=str(self.cache_dir),
                    local_files_only=local_only,
                    trust_remote_code=True,
                ).to(self.device)
                break
            except OSError:
                if not local_only:
                    raise
        assert self._model is not None and self._tokenizer is not None
        self._model.eval()

    @torch.inference_mode()
    def score(
        self,
        query: str,
        documents: Sequence[str],
        instruction: str = "",
        batch_size: int = 16,
    ) -> list[float]:
        del instruction  # Standard cross-encoders score (query, document) pairs directly.
        if not documents:
            return []
        self.load()
        assert self._tokenizer is not None

        n = len(documents)
        order = sorted(range(n), key=lambda i: len(documents[i])) if n > 1 else [0]
        scores = [0.0] * n
        with self._lock:
            for start in range(0, n, batch_size):
                batch_indices = order[start:start + batch_size]
                batch_docs = [documents[i] for i in batch_indices]
                batch_queries = [query] * len(batch_docs)
                if self._ort_session is not None:
                    encoded = self._tokenizer(
                        batch_queries,
                        batch_docs,
                        padding=True,
                        truncation=True,
                        max_length=self.max_length,
                        return_tensors="np",
                    )
                    feed = {
                        k: np.asarray(v, dtype=np.int64)
                        for k, v in encoded.items()
                        if k in self._ort_input_names
                    }
                    if "token_type_ids" in self._ort_input_names and "token_type_ids" not in feed:
                        feed["token_type_ids"] = np.zeros_like(feed["input_ids"], dtype=np.int64)
                    logits = self._ort_session.run([self._ort_output_name], feed)[0]
                    probs = _logits_to_probs(logits)
                else:
                    assert self._model is not None
                    encoded = self._tokenizer(
                        batch_queries,
                        batch_docs,
                        padding=True,
                        truncation=True,
                        max_length=self.max_length,
                        return_tensors="pt",
                    )
                    encoded = {k: v.to(self.device) for k, v in encoded.items()}
                    logits = self._model(**encoded).logits
                    probs = _logits_to_probs(logits.detach().float().cpu().numpy())
                for idx, p in zip(batch_indices, probs):
                    scores[idx] = float(p)
        return scores


def create_reranker(
    model_id: str = RERANK_MODEL_ID,
    cache_dir: pathlib.Path = MODELS_DIR,
    device: str | None = None,
    num_threads: int | None = None,
) -> Qwen3Reranker | CrossEncoderReranker:
    """Instantiate the configured reranker model."""
    if "qwen" in model_id.lower():
        return Qwen3Reranker(
            model_id=model_id,
            cache_dir=cache_dir,
            device=device,
        )
    return CrossEncoderReranker(
        model_id=model_id,
        cache_dir=cache_dir,
        device=device,
        num_threads=num_threads,
    )
