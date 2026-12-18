#!/usr/bin/env python3
"""Package passive illustrations as a portable manual. No Pi configuration is used."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from html import escape
from itertools import groupby
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parent
SKILL = Path.home() / ".codex/skills/teenage-engineering-visualizations"
RECEIPT = ROOT / "exports.json"


def read(path):
    return path.read_text(encoding="utf-8")


def render(path, skill, folder, verify):
    def run(script, *args):
        subprocess.run([sys.executable, "-B", f"scripts/{script}.py", *args], cwd=skill, check=True)

    run("render", path, "--layout", "slide", "--output", folder, "--formats", "svg,html")
    run("validate", folder, "--browser" if verify else "--no-auto-browser")
    frames = []
    # The skill scopes every SVG identifier. Share just the font faces across views.
    for state in json.loads(read(folder / "index.json"))["states"]:
        svg = read(folder / state["svg"])
        fonts = re.search(r"<style>(@font-face.*?)</style>", svg, re.S)
        if not fonts:
            raise ValueError(f"Missing embedded fonts in {path}")
        frames.append(svg.replace(fonts[0], "", 1))
    if len(frames) != 2:
        raise ValueError("Each chapter compares two views of the same task.")
    return frames, fonts[1]


def sources(spec):
    links = []
    for link in spec["source_links"]:
        url = link["url"]
        target, _, fragment = url.partition("#")
        path = (ROOT / target).resolve()
        if not path.is_relative_to(ROOT.parents[1]) or not path.is_file() or ":" in url:
            raise ValueError(f"Expected a local project reference in {spec['id']}")
        if fragment:
            headings = re.findall(r"^#+ (.+)$", read(path), re.M) if path.suffix == ".md" else []
            anchors = {re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-") for heading in headings}
            if fragment not in anchors:
                raise ValueError(f"Missing source heading in {spec['id']}: {url}")
        links.append(f'<a href="{escape(url)}">{escape(link["label"])}</a>')
    return "".join(links)


def chapter(spec, number, frames):
    slug, notes = spec["id"], spec["technical"]
    toggles, figures = [], []
    for index, (step, state, art) in enumerate(zip(spec["steps"], spec["states"], frames), 1):
        label = escape(step["title"])
        x, y = state["detail"]
        toggles.append(f'<a href="#{slug}-{index}" data-view="{index}"><span>{index}</span> {label}</a>')
        figures.append(f"""
        <figure id="{slug}-{index}">
          <h3>{index} &nbsp; {label}</h3>
          <div class="art" data-detail="{x} {y}">{art}</div>
          <figcaption>
            <p>{escape(step["body"])}</p>
            <p class="observation">{escape(state["caption"])}</p>
          </figcaption>
        </figure>""")
    paragraphs = "".join(f"<p>{escape(note)}</p>" for note in notes["notes"])
    return f"""
    <article id="{slug}" aria-labelledby="title-{slug}" data-number="{number:02}">
      <div class="section-name">Home Pi &nbsp; / &nbsp; {escape(spec["eyebrow"])} &nbsp; / &nbsp; {number:02}</div>
      <h2 id="title-{slug}" tabindex="-1">{escape(spec["title"])}</h2>
      <p class="intro">{escape(spec["summary"])}</p>
      <div class="tools">
        <nav aria-label="Compare views">{''.join(toggles)}</nav>
        <button class="zoom" type="button" aria-label="Enlarge drawing" aria-haspopup="dialog">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
            <circle cx="10" cy="10" r="7"/><path d="M15 15L22 22M6 10H14M10 6V14"/>
          </svg><span>Enlarge</span>
        </button>
      </div>
      {''.join(figures)}
      <details>
        <summary>Technical notes</summary>
        <div class="notes">{paragraphs}
          <code>{escape(notes["example"])}</code>
          <h3>In this repository</h3>
          <div class="sources">{sources(spec)}</div>
        </div>
      </details>
      <footer>Home Pi &nbsp; / &nbsp; Example only &nbsp; · &nbsp; Check your own devices <span>{number:02}</span></footer>
    </article>"""


def contents(specs):
    count = 0
    for group, items in groupby(specs, key=lambda s: s["eyebrow"]):
        yield f"<h2>{escape(group)}</h2>"
        for item in items:
            count += 1
            yield (f'<a href="#{item["id"]}"><span>{count:02}</span>'
                   f'{escape(item["topic"])}</a>')


def load_chapters():
    """Keep this check runnable in CI without the authoring skill or a browser."""
    specs, artwork = {}, set()
    for path in sorted((ROOT / "figures").glob("*.json")):
        spec = json.loads(read(path))
        slug = spec["id"]
        if (not re.fullmatch("[a-z][a-z-]*", slug) or slug in specs
                or spec["provenance"] != "illustrative" or spec["schema_version"] != 1
                or len(spec["states"]) != 2 or len(spec["steps"]) != 2):
            raise ValueError(f"Expected a unique, two-view example in {path.name}")
        for index, (step, state) in enumerate(zip(spec["steps"], spec["states"]), 1):
            drawing = ROOT / "art" / f"{slug}-{index}.svg"
            if (state["artwork"] != f"../art/{drawing.name}" or drawing.is_symlink()
                    or state["id"] != step["id"] or state["label"] != step["title"]):
                raise ValueError(f"Check the drawing and step for {drawing.name}")
            svg = ET.parse(drawing).getroot()
            x, y = state["detail"]
            if (svg.get("viewBox") != "0 0 1200 675" or not svg.findtext("{*}title")
                    or not svg.findtext("{*}desc") or type(x) is not int or type(y) is not int
                    or not 0 <= x <= 1200 or not 0 <= y <= 675):
                raise ValueError(f"Check title, description, dimensions and detail point for {drawing.name}")
            artwork.add(drawing)
        sources(spec)
        specs[slug] = path, spec
    if not specs or artwork != set((ROOT / "art").glob("*.svg")):
        raise ValueError("Every drawing must belong to a pair in the guide.")
    help_page = list(specs).index("dns") + 1
    cards = read(ROOT.parent / "household/homer.example.yml").splitlines()
    if f'url: "/assets/home-help.pdf#page={help_page}"' not in {line.strip() for line in cards}:
        raise ValueError("The Homer help card must open the Wi-Fi chapter in the PDF.")
    return list(specs.values())


def fingerprints():
    """Record complete source and export versions only after a successful PDF build."""
    inputs = [ROOT / name for name in ("build.py", "manual.html.in", "guide.js", "guide.css", "print.cjs")]
    inputs += sorted((ROOT / "figures").glob("*.json")) + sorted((ROOT / "art").glob("*.svg"))
    source = hashlib.sha256()
    for path in inputs:
        source.update(path.name.encode() + b"\0" + read(path).encode() + b"\0")
    return {"sources": source.hexdigest(), "index.html": hashlib.sha256(read(ROOT / "index.html").encode()).hexdigest(),
            "household.pdf": hashlib.sha256((ROOT / "household.pdf").read_bytes()).hexdigest()}


def build(chapters, skill, verify):
    pages = []
    with tempfile.TemporaryDirectory() as temp:
        for number, (file, spec) in enumerate(chapters, 1):
            frames, fonts = render(file, skill, Path(temp) / file.stem, verify)
            pages.append(chapter(spec, number, frames))
    specs = [spec for _, spec in chapters]
    colors = json.loads(read(skill / "assets/tokens.json"))["colors"]
    variables = ";".join(f"--{key}:{value}" for key, value in colors.items())
    licenses = "\n".join(read(path) for path in sorted((skill / "assets/fonts").glob("*LICENSE.txt")))
    css = f"/*\n{licenses}\n*/\n{fonts}\n:root{{{variables}}}\n" + read(ROOT / "guide.css")
    page = Template(read(ROOT / "manual.html.in")).substitute(
        css=css, contents="\n".join(contents(specs)), chapters="\n".join(pages), js=read(ROOT / "guide.js"))
    # Removing embedded font blocks and empty controls leaves indented blank lines.
    (ROOT / "index.html").write_text(re.sub(r"(?m)^[ \t]+$", "", page), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", type=Path, default=SKILL, help="Installed visualization skill directory")
    parser.add_argument("--browser", action="store_true", help="Check actual SVG glyph bounds in local Chromium")
    parser.add_argument("--pdf", action="store_true", help="Validate in Chromium and export the printable guide")
    parser.add_argument("--check", action="store_true", help="Check source pairs, links and both exports without rendering")
    options = parser.parse_args()
    if options.check and (options.browser or options.pdf):
        parser.error("--check is read-only. Use --pdf separately to regenerate the guide.")
    items = load_chapters()
    if options.check:
        if not RECEIPT.is_file() or fingerprints() != json.loads(read(RECEIPT)):
            sys.exit("The guide changed. Rebuild with python3 -B docs/guide/build.py --pdf and review both exports.")
        print(f"PASS: {len(items)} paired chapters, source links and matching HTML and PDF exports.")
        sys.exit(0)
    skill_path = options.skill.expanduser().resolve()
    build(items, skill_path, options.browser or options.pdf)
    if options.pdf:
        subprocess.run(["node", ROOT / "print.cjs", skill_path], cwd=ROOT, check=True)
        RECEIPT.write_text(json.dumps(fingerprints(), indent=2) + "\n", encoding="utf-8")
