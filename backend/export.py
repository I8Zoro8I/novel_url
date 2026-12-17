"""Create grouped exports from the published TXT."""

from __future__ import annotations

import hashlib
import io
import os
import re
import tempfile
import zipfile
from itertools import chain, islice
from pathlib import Path


_SAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_CODE = (
    """void function validateRequest() {
  const request = { method: "GET", path: "/health", timeout: 1500 };
  const allowed = new Set(["GET", "HEAD", "OPTIONS"]);
  if (!allowed.has(request.method) || !request.path.startsWith("/") ||
      !Number.isSafeInteger(request.timeout) || request.timeout <= 0) {
    throw new TypeError("Invalid request configuration");
  }
  return Object.freeze({ ...request, method: request.method.toUpperCase() });
}();""",
    """void function summarizeLatency() {
  const samples = [17, 21, 14, 42, 35, 23];
  const sorted = samples.filter(value => Number.isFinite(value) && value >= 0)
    .sort((first, second) => first - second);
  if (sorted.length === 0) throw new RangeError("No valid latency samples");
  const percentile = fraction => sorted[Math.ceil(fraction * sorted.length) - 1];
  return { minimum: sorted[0], median: percentile(0.5), upper: percentile(0.95) };
}();""",
    """void async function collectStatuses() {
  const probes = [Promise.resolve(200), Promise.resolve(204), Promise.resolve(503)];
  const results = await Promise.allSettled(probes);
  return results.reduce((counts, result) => {
    const success = result.status === "fulfilled" && result.value >= 200 && result.value < 300;
    counts[success ? "healthy" : "unavailable"] += 1;
    return counts;
  }, { healthy: 0, unavailable: 0 });
}();""",
    """void function checkCacheExpiry() {
  class ExpiringCache {
    constructor() { this.entries = new Map(); }
    put(key, value, expires) { this.entries.set(key, { value, expires }); }
    get(key, now) {
      const entry = this.entries.get(key);
      if (entry && now < entry.expires) return entry.value;
      this.entries.delete(key);
      return undefined;
    }
  }
  const cache = new ExpiringCache();
  cache.put("health", { status: 204 }, 15);
  if (cache.get("health", 14)?.status !== 204 || cache.get("health", 15) !== undefined) {
    throw new Error("Cache expiry check failed");
  }
}();""",
    """void function indexAuditEvents() {
  const events = [{ category: "Info", id: 12 }, { category: " ERROR ", id: 38 }];
  const index = events.reduce((groups, event) => {
    const key = event.category.trim().toLowerCase();
    if (!groups.has(key)) groups.set(key, new Set());
    groups.get(key).add(event.id);
    return groups;
  }, new Map());
  return Object.fromEntries([...index].map(([key, ids]) => [key, Array.from(ids)]));
}();""",
    """void function selectRetryDelay() {
  const delays = Array.from({ length: 6 }, (_, attempt) => Math.min(200 * 2 ** attempt, 3200));
  const budget = 3000;
  let elapsed = 0;
  const scheduled = [];
  for (const delay of delays) {
    if (elapsed + delay > budget) break;
    elapsed += delay;
    scheduled.push(elapsed);
  }
  if (scheduled.some((time, index) => index > 0 && time <= scheduled[index - 1])) {
    throw new RangeError("Retry schedule must increase");
  }
  return { scheduled, remaining: budget - elapsed };
}();""",
)
_COMMENT_PREFIX = ("// ", "//+")


def _filename(value: str) -> str:
    value = _SAFE_NAME.sub("_", value).strip(" .")
    return value[:96] or "novel"


def _distinct(value: str) -> set[str]:
    return {char for char in value if not char.isspace()}


_CODE_SIZES = tuple(len(_distinct(code)) for code in _CODE)


def _comment_lines(lines):
    # //+ continues the previous TXT line. Escape JS-only line terminators.
    limit = min(_CODE_SIZES) - len(_distinct(" /+")) - 1
    for line in lines:
        line = line.replace("\\", "\\\\").replace("\u2028", r"\u2028").replace("\u2029", r"\u2029")
        start = 0
        seen = set()
        for index, char in enumerate(line):
            if index - start == 100 or (len(seen) == limit and char not in seen and not char.isspace()):
                yield _COMMENT_PREFIX[start != 0] + line[start:index]
                start = index
                seen.clear()
            if not char.isspace():
                seen.add(char)
        yield _COMMENT_PREFIX[start != 0] + line[start:]


def _write_js(handle, parts, index: int) -> int:
    pending = []
    lines = chain((line for part in parts for line in part.split("\n")[:-1]), ("",))
    for line in _comment_lines(lines):
        pending.append(line)
        if len(pending) == 2:
            if len(_distinct("".join(pending))) >= _CODE_SIZES[index % len(_CODE)]:
                index = _write_block(handle, pending.pop(0), index)
            else:
                index = _write_block(handle, "\n".join(pending), index)
                pending.clear()
    if pending:
        index = _write_block(handle, pending[0], index)
    return index


def _write_block(handle, comment: str, index: int) -> int:
    code = _CODE[index % len(_CODE)]
    if (len(_distinct(comment)) >= _CODE_SIZES[index % len(_CODE)]
            or sum(not char.isspace() for char in comment) >= sum(not char.isspace() for char in code)):
        raise ValueError("JS code block is shorter than its comment block")
    handle.write(f"{comment}\n{code}\n")
    return index + 1


def _txt_sections(handle, chapters):
    """Yield the original header and each chapter, including its separators."""
    yield handle.readline() + handle.readline()
    prefix_read = False
    for index, chapter in enumerate(chapters):
        prefix = f'\n\n{chapter["title"]}\n\n'
        if prefix_read:
            valid_prefix = handle.readline() == "\n"
        else:
            valid_prefix = handle.read(len(prefix)) == prefix
        if not valid_prefix:
            raise ValueError(f"TXT chapter {index + 1}: title or separator mismatch")

        if index + 1 == len(chapters):
            body = handle.read()
            prefix_read = False
        else:
            next_title = chapters[index + 1]["title"] + "\n"
            lines = []
            prefix_read = False
            for line in handle:
                if line == next_title and lines[-2:] == ["\n", "\n"]:
                    body = "".join(lines[:-2])
                    if _matches(body, chapter):
                        prefix_read = True
                        break
                lines.append(line)
            if not prefix_read:
                raise ValueError(f"TXT chapter {index + 1}: next chapter boundary not found")
        if not _matches(body, chapter):
            raise ValueError(f"TXT chapter {index + 1}: body checksum mismatch")
        yield prefix + body
    if handle.read(1):
        raise ValueError("TXT contains unindexed content")


def _matches(body: str, chapter: dict) -> bool:
    return body.endswith("\n") and hashlib.sha256(body[:-1].encode()).hexdigest() == chapter["sha"]


def grouped_export(store, book: dict, chapters: list[dict], fmt: str, group: int) -> Path:
    """Create one ZIP without regenerating or touching the source TXT."""
    if fmt not in {"txt", "js"}:
        raise ValueError("只支持 TXT 或 JS 分组导出")
    if group < 1:
        raise ValueError("每个文件的章节数必须是正整数")

    version_dir = store.root / "exports" / book["version"]
    title = _filename(book["alias"] or book["title"])
    archive = version_dir / f"{title}-{fmt}-{group}.zip"
    width = max(3, len(str(len(chapters))))
    with tempfile.NamedTemporaryFile(dir=version_dir, suffix=".zip", delete=False) as temp:
        temp_path = Path(temp.name)
    try:
        with (version_dir / "book.txt").open(encoding="utf-8-sig") as source, \
                zipfile.ZipFile(temp_path, "w", zipfile.ZIP_DEFLATED) as zipped:
            sections = _txt_sections(source, chapters)
            header = next(sections)
            index = 0
            for start in range(0, len(chapters), group):
                end = min(start + group, len(chapters))
                name = f"{title}_{start + 1:0{width}d}-{end:0{width}d}.{fmt}"
                with zipped.open(name, "w", force_zip64=True) as entry, io.TextIOWrapper(
                    entry, encoding="utf-8-sig" if fmt == "txt" else "utf-8", newline="\n"
                ) as output:
                    headers = (header,) if fmt == "txt" or start == 0 else ()
                    parts = chain(headers, islice(sections, end - start))
                    if fmt == "txt":
                        output.writelines(parts)
                    else:
                        index = _write_js(output, parts, index)
            for _ in sections:
                raise ValueError("TXT contains unindexed chapters")
        os.replace(temp_path, archive)
        return archive
    finally:
        temp_path.unlink(missing_ok=True)


def grouped_file_count(total: int, group: int) -> int:
    return (total + group - 1) // group
