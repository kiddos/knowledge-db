"""GPU/CPU wrappers for Qwen3-Embedding-0.6B and Qwen3-Reranker-0.6B."""

from __future__ import annotations

import pathlib
import threading
from typing import Sequence

import numpy as np
import torch
import torch.nn.functional as F
from transformers import AutoModel, AutoModelForCausalLM, AutoTokenizer

from knowledge_db.config import EMBED_MODEL_ID, MODELS_DIR, RERANK_MODEL_ID

_RERANK_PREFIX = (
    '<|im_start|>system\nJudge whether the Document meets the requirements '
    'based on the Query and the Instruct provided. Note that the answer can '
    'only be "yes" or "no".<|im_end|>\n<|im_start|>user\n'
)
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


def _last_token_pool(
    last_hidden_states: torch.Tensor, attention_mask: torch.Tensor
) -> torch.Tensor:
    left_padding = bool(attention_mask[:, -1].sum() == attention_mask.shape[0])
    if left_padding:
        return last_hidden_states[:, -1]
    sequence_lengths = attention_mask.sum(dim=1) - 1
    batch_size = last_hidden_states.shape[0]
    return last_hidden_states[
        torch.arange(batch_size, device=last_hidden_states.device),
        sequence_lengths,
    ]


class Qwen3Embedder:
    """Lazy-loadable wrapper around Qwen/Qwen3-Embedding-0.6B."""

    def __init__(
        self,
        model_id: str = EMBED_MODEL_ID,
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
        if sort_by_length and n > 1:
            order = sorted(range(n), key=lambda i: len(texts[i]))
        else:
            order = list(range(n))

        out: np.ndarray | None = None
        with self._lock:
            pos = 0
            while pos < n:
                batch_indices: list[int] = []
                est_max_tok = 1
                while pos < n and len(batch_indices) < batch_size:
                    idx = order[pos]
                    est_tok = min(eff_max_len, max(16, (len(texts[idx]) + 1) // 2))
                    next_max_tok = max(est_max_tok, est_tok)
                    if batch_indices and next_max_tok * (len(batch_indices) + 1) > max_tokens_per_batch:
                        break
                    batch_indices.append(idx)
                    est_max_tok = next_max_tok
                    pos += 1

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
                pooled = _last_token_pool(
                    outputs.last_hidden_state, encoded["attention_mask"]
                )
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
            self._prefix_tokens = self._tokenizer.encode(
                _RERANK_PREFIX, add_special_tokens=False
            )
            self._suffix_tokens = self._tokenizer.encode(
                _RERANK_SUFFIX, add_special_tokens=False
            )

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

        body_budget = (
            self.max_length - len(self._prefix_tokens) - len(self._suffix_tokens)
        )
        scores: list[float] = []
        with self._lock:
            for start in range(0, len(documents), batch_size):
                batch_docs = documents[start : start + batch_size]
                pairs = [
                    f"<Instruct>: {instruction}\n<Query>: {query}\n<Document>: {doc}"
                    for doc in batch_docs
                ]
                token_lists = [
                    self._prefix_tokens
                    + self._tokenizer.encode(
                        pair,
                        truncation=True,
                        max_length=body_budget,
                        add_special_tokens=False,
                    )
                    + self._suffix_tokens
                    for pair in pairs
                ]
                padded = self._tokenizer.pad(
                    {"input_ids": token_lists},
                    padding=True,
                    return_tensors="pt",
                )
                padded = {k: v.to(self.device) for k, v in padded.items()}
                hidden = self._model.model(
                    **padded, use_cache=False
                ).last_hidden_state[:, -1, :]
                logits = self._model.lm_head(hidden)
                pair_logits = torch.stack(
                    [logits[:, self._token_false_id], logits[:, self._token_true_id]],
                    dim=1,
                ).float()
                probs = F.log_softmax(pair_logits, dim=1)[:, 1].exp().tolist()
                scores.extend(float(p) for p in probs)
        return scores
