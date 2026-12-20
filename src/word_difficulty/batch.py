"""Combine parsed documents without losing source boundaries or filenames."""

import hashlib
import json
from collections import Counter
from dataclasses import replace

from .models import Document


def batch_identity(files: list[tuple[str, bytes]]) -> str:
    manifest = [(name, hashlib.sha256(content).hexdigest()) for name, content in files]
    return hashlib.sha256(json.dumps(manifest, ensure_ascii=False).encode("utf-8")).hexdigest()


def combine_documents(documents: list[Document]) -> Document:
    if not documents:
        raise ValueError("没有可分析的文件。")
    if len(documents) == 1:
        return documents[0]
    counts = Counter(document.name for document in documents)
    labels = [
        f"{document.name}（文件 {index}）" if counts[document.name] > 1 else document.name
        for index, document in enumerate(documents, 1)
    ]
    segments = []
    warnings = []
    source_hashes = {}
    for label, document in zip(labels, documents, strict=True):
        segments.extend(
            replace(segment, location=f"{label} · {segment.location}", source_file=label)
            for segment in document.segments
        )
        warnings.extend(f"{label}：{warning}" for warning in document.warnings)
        if document.name in document.source_hashes:
            source_hashes[label] = document.source_hashes[document.name]
    return Document(f"合并词表_{len(documents)}个文件", segments, warnings, labels, source_hashes)
