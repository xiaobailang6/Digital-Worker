import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException


def parse_document(suffix: str, data: bytes) -> tuple[str, str]:
    if suffix == ".pdf":
        exe = shutil.which(os.getenv("MINERU_BIN", "mineru"))
        if not exe:
            raise HTTPException(503, "PDF 解析需要 MinerU 2.x，请配置 MINERU_BIN。")
        with TemporaryDirectory() as temp:
            root = Path(temp)
            src = root / "document.pdf"
            out = root / "output"
            src.write_bytes(data)
            try:
                subprocess.run([exe, "-p", str(src), "-o", str(out), "-b", "pipeline"],
                               check=True, timeout=600, stdout=subprocess.DEVNULL)
            except subprocess.TimeoutExpired as exc:
                raise HTTPException(504, "MinerU 解析超过 10 分钟。") from exc
            except subprocess.CalledProcessError as exc:
                raise HTTPException(422, "MinerU 解析失败，请检查 PDF 和模型安装。") from exc
            md = next(out.rglob("document.md"), None)
            if not md:
                raise HTTPException(422, "MinerU 未生成 Markdown。")
            return md.read_text(encoding="utf-8"), "MinerU"

    try:
        from docling.datamodel.base_models import InputFormat
        from docling.document_converter import DocumentConverter
    except ImportError as exc:
        raise HTTPException(503, "文本解析需要安装 requirements-text.txt。") from exc
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "文本文件需要使用 UTF-8 编码。") from exc
    converter = DocumentConverter(allowed_formats=[InputFormat.MD])
    return converter.convert_string(content, format=InputFormat.MD).document.export_to_markdown(), "Docling"
