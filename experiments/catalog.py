"""One authoritative set of views. Never substitute geometry when an asset is missing."""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from gfxhpc.scenes import Scene, load_scene

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"


@dataclass(frozen=True)
class View:
    name: str
    family: str
    title: str

    @property
    def path(self) -> Path:
        parent = ASSETS / "views" if self.family == "subway" else ROOT / "scenes" / "benchmarks"
        return parent / f"{self.name}.toml"

    @property
    def mesh(self) -> str:
        return "subway" if self.family == "subway" else self.name


VIEWS = (
    View("sponza-intel", "sponza", "Intel New Sponza"),
    View("bistro-interior", "bistro", "Amazon Bistro Interior"),
    View("emerald-square", "emerald", "NVIDIA Emerald Square"),
    View("bistro-exterior", "bistro", "Amazon Bistro Exterior"),
    View("subway-platform", "subway", "Subway Platform"),
    View("subway-train", "subway", "Subway Train"),
)
BY_NAME = {view.name: view for view in VIEWS}
NAMES = tuple(BY_NAME)
PUBLIC = tuple(view.name for view in VIEWS if view.family != "subway")


def load_view(name: str) -> Scene:
    if name not in BY_NAME:
        raise ValueError(f"Unknown research view: {name}")
    view = BY_NAME[name]
    if view.family == "subway":
        if not view.path.is_file():
            raise ValueError(
                "Missing Subway. Import a licensed model as described in docs/subway.md"
            )
        from tools.subway import verify

        verify(ASSETS)
    scene = load_scene(view.path)
    expected = ASSETS / "cache" / f"{view.mesh}.bin"
    if not scene.mesh or scene.mesh.local_path().resolve() != expected.resolve():
        raise ValueError(f"Unexpected geometry for {name}")
    info = json.loads(expected.with_suffix(".bin.json").read_text(encoding="utf-8"))
    if info.get("sha256") != scene.mesh.sha256 or info.get("triangles") != scene.triangle_count:
        raise ValueError(f"Invalid mesh metadata for {name}")
    if info.get("material") != "neutral" or info.get("preset") != view.mesh:
        raise ValueError(f"Wrong preset or material for {name}. Expected neutral geometry.")
    if view.family != "subway":
        from tools.fetch import SOURCES

        if info.get("source_sha256") != SOURCES[name].files[0].sha256:
            raise ValueError(f"Source differs from the published {name} dataset")
    return scene


def select(names: list[str] | tuple[str, ...]) -> dict[str, Scene]:
    if not names or len(set(names)) != len(names):
        raise ValueError("Supply at least one view, without duplicates")
    scenes = {name: load_view(name) for name in names}
    if len({s.sha256 for s in scenes.values()}) != len(names):
        raise ValueError("Duplicate view in experiment")
    return scenes


def transfer_pairs(names: tuple[str, ...], within: bool) -> list[tuple[str, str]]:
    return [
        (source, target)
        for source in names
        for target in names
        if source != target and (BY_NAME[source].family == BY_NAME[target].family) == within
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--public-only", action="store_true", help="Check just the four public views"
    )
    args = parser.parse_args()
    missing = 0
    for name in PUBLIC if args.public_only else NAMES:
        try:
            scene = load_view(name)
        except (ValueError, KeyError, OSError) as exc:
            print(f"{name}: BLOCKED ({exc})")
            missing += 1
        else:
            print(f"{name}: OK, {scene.triangle_count:,} triangles, view {scene.sha256[:16]}")
    return int(missing != 0)


if __name__ == "__main__":
    raise SystemExit(main())
