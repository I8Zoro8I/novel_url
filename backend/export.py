"""Grouped TXT and JavaScript exports."""

from __future__ import annotations

import os
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path


_SAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
def _code(fragment: str, variant: int) -> str:
    """Generate varied, executable logic that processes the current text fragment."""
    encoded = json.dumps(fragment, ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    templates = (
        f"""(() => {{
  const fragment = {encoded};
  const entries = new Map([["text", fragment], ["length", [...fragment].length], ["lines", fragment.split("\\n").length]]);
  const summary = [...entries].reduce((result, [key, value]) => {{
    result[key] = value;
    return result;
  }}, {{}});
  if (summary.length !== [...summary.text].length) throw new Error("text length mismatch");
  return summary;
}})();""",
        f"""(() => {{
  const fragment = {encoded};
  const lines = fragment.split("\\n");
  const records = lines.map((text, index) => ({{ index, text, empty: text.trim().length === 0, size: [...text].length }}));
  const nonEmpty = records.filter(record => !record.empty);
  const total = records.reduce((sum, record) => sum + record.size, records.length - 1);
  if (total !== [...fragment].length || nonEmpty.length > records.length) throw new Error("line analysis failed");
  return {{ records, nonEmpty: nonEmpty.length, total }};
}})();""",
        f"""(async () => {{
  const fragment = {encoded};
  const inspect = async value => ({{ value, checksum: [...value].reduce((sum, char) => sum + char.codePointAt(0), 0) }});
  const result = await inspect(fragment);
  if (result.value !== fragment || result.checksum < 0) throw new Error("async inspection failed");
  return result;
}})();""",
        f"""(() => {{
  class FragmentCache {{
    constructor() {{ this.items = new Map(); }}
    set(key, value) {{ this.items.set(key, value); return value; }}
    get(key) {{ return this.items.get(key); }}
  }}
  const cache = new FragmentCache();
  const fragment = {encoded};
  cache.set("fragment", {{ value: fragment, characters: [...fragment].length }});
  const stored = cache.get("fragment");
  if (!stored || stored.value !== fragment) throw new Error("cache lookup failed");
  return stored;
}})();""",
        f"""(() => {{
  const fragment = {encoded};
  const schema = {{ value: "string", characters: "number", hasNewline: "boolean" }};
  const record = {{ value: fragment, characters: [...fragment].length, hasNewline: fragment.includes("\\n") }};
  const valid = Object.entries(schema).every(([key, type]) => typeof record[key] === type);
  const copy = Object.fromEntries(Object.entries(record));
  if (!valid || copy.value !== fragment) throw new TypeError("fragment validation failed");
  return Object.freeze(copy);
}})();""",
        f"""(() => {{
  const fragment = {encoded};
  const words = fragment.trim().split(/\\s+/).filter(Boolean);
  const index = words.reduce((table, word, position) => {{
    const key = word.toLocaleLowerCase();
    table[key] = (table[key] || []).concat(position);
    return table;
  }}, Object.create(null));
  const positions = Object.values(index).flat();
  if (positions.length !== words.length || positions.some(position => position < 0)) throw new Error("word index failed");
  return {{ words: words.length, unique: Object.keys(index).length, positions }};
}})();""",
    )
    code = templates[variant % len(templates)]
    if _code_size(code) <= _comment_size(fragment):
        raise ValueError("JS code block is shorter than its comment block")
    return code


def _filename(value: str) -> str:
    value = _SAFE_NAME.sub("_", value).strip(" .")
    return value[:96] or "novel"


def _comment_size(value: str) -> int:
    return len({char for char in value if not char.isspace()})


def _code_size(value: str) -> int:
    return len({char for char in value if not char.isspace()})


def _comment_chunks(text: str):
    """Yield one or two original lines without inserting synthetic line breaks."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for offset in range(0, len(lines), 2):
        yield "\n".join(lines[offset:offset + 2])


def _write_js(handle, text: str, variant: int) -> int:
    count = 0
    for comment in _comment_chunks(text):
        handle.write("\n".join("//" + line for line in comment.split("\n")) + "\n")
        handle.write(_code(comment, variant + count) + "\n")
        count += 1
    return count


def _write_txt(handle, book: dict, chapters: list[dict], store) -> None:
    handle.write((book["alias"] or book["title"]) + "\n" + (book["author"] or "") + "\n")
    for chapter in chapters:
        body = store.read(chapter["sha"])
        handle.write(f'\n\n{chapter["title"]}\n\n{body}\n')


def _write_js_file(handle, book: dict, chapters: list[dict], store, start: int) -> int:
    title = book["alias"] or book["title"]
    author = book["author"] or ""
    parts = [title + "\n" + author + "\n"]
    for chapter in chapters:
        body = store.read(chapter["sha"])
        parts.append("\n\n" + chapter["title"] + "\n\n" + body + "\n")
    return _write_js(handle, "".join(parts), start)


def grouped_export(store, book: dict, chapters: list[dict], fmt: str, group: int) -> Path:
    """Create grouped files and a ZIP, returning the ZIP path."""
    if fmt not in {"txt", "js"}:
        raise ValueError("只支持 TXT 或 JS 分组导出")
    if group < 1:
        raise ValueError("每个文件的章节数必须是正整数")

    version_dir = store.root / "exports" / book["version"]
    grouped_dir = version_dir / "grouped"
    grouped_dir.mkdir(parents=True, exist_ok=True)
    title = _filename(book["alias"] or book["title"])
    target = grouped_dir / f"{fmt}-{group}"
    temporary = Path(tempfile.mkdtemp(prefix=f".{fmt}-{group}-", dir=grouped_dir))
    files: list[str] = []
    width = max(3, len(str(len(chapters))))
    try:
        for start in range(0, len(chapters), group):
            batch = chapters[start:start + group]
            end = start + len(batch)
            path = temporary / f"{title}_{start + 1:0{width}d}-{end:0{width}d}.{fmt}"
            with path.open("w", encoding="utf-8-sig" if fmt == "txt" else "utf-8", newline="\n") as handle:
                if fmt == "txt":
                    _write_txt(handle, book, batch, store)
                else:
                    _write_js_file(handle, book, batch, store, start)
                handle.flush()
                os.fsync(handle.fileno())
            files.append(path.name)

        if target.exists():
            shutil.rmtree(target)
        os.replace(temporary, target)
        archive = version_dir / f"{title}-{fmt}-{group}.zip"
        with tempfile.NamedTemporaryFile(dir=version_dir, suffix=".zip", delete=False) as temp:
            temp_path = Path(temp.name)
        try:
            with zipfile.ZipFile(temp_path, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zipped:
                for name in files:
                    zipped.write(target / name, name)
            os.replace(temp_path, archive)
        finally:
            temp_path.unlink(missing_ok=True)
        return archive
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def grouped_file_count(total: int, group: int) -> int:
    return (total + group - 1) // group
