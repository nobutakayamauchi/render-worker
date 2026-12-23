"""Incremental, silent RTS-Signal-Feeds render. Run with Python 3 on Linux."""
import argparse
import fcntl
import hashlib
import json
import os
import platform
import subprocess as sp
import tempfile
from pathlib import Path

from masks import masks

HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT, FPS, COUNT = 720, 1280, 24, 384
SIZE = WIDTH * HEIGHT * 3
DEFAULT_CACHE = HERE / ".work"
FORMAT = f"night-v1/{WIDTH}x{HEIGHT}/rgb24/{FPS}/{COUNT}"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(*fields):
    return digest(json.dumps(fields, separators=(",", ":")).encode())


def build(work):
    """The binary binds camera, geometry, paint, timing and RNG to the cache."""
    binary = work / "night"
    sp.run(["g++", "-std=c++17", "-fopenmp", "-O3", str(HERE / "night.cpp"),
            "-o", str(binary)], check=True)
    return identity(FORMAT, platform.machine(), platform.libc_ver(), digest(binary.read_bytes()))


def frame_keys(plan, engine, nodes):
    keys = []
    seen = set()
    for i, line in enumerate(plan.splitlines()):
        fields = line.split()
        names = fields[1:]
        if (not names or fields[0] != str(i) or len(set(names)) != len(names)
                or not nodes.keys() >= set(names)):
            raise ValueError(f"Invalid dependency plan at frame {i}")
        seen.update(names)
        keys.append(identity(engine, i, [(name, nodes[name]) for name in names]))
    if len(keys) != COUNT or seen != nodes.keys():
        raise ValueError("Incomplete dependency plan")
    return keys


def ranges(indices):
    result = []
    for i in indices:
        if result and result[-1][1] + 1 == i:
            result[-1][1] = i
        else:
            result.append([i, i])
    return result


def cached(path, key):
    """Each entry binds the expected frame key to the exact RGB bytes."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size != SIZE + 64:
        return None
    with path.open("rb") as stream:
        if stream.read(32) != key:
            return None
        expected = stream.read(32)
        rgb = stream.read(SIZE)
    if len(rgb) == SIZE and checksum(key, rgb) == expected:
        return rgb
    return None


def checksum(key, rgb):
    h = hashlib.sha256(key)
    h.update(rgb)
    return h.digest()


def changes(cache, nodes, engine):
    """Informational only. Frame validity is independent of this index."""
    index = cache / "index.json"
    try:
        with index.open("rb") as handle:
            previous = json.loads(handle.read(128 * 1024))
        old = previous["nodes"]
        if not isinstance(old, dict):
            raise ValueError("Invalid node index")
        return dict(changed_nodes=sorted(k for k in nodes if nodes[k] != old.get(k)),
                    engine_changed=engine != previous["engine"])
    except (OSError, KeyError, TypeError, ValueError):
        return dict(changed_nodes=None, engine_changed=None)


def draw(work, indices, emit, full=False):
    """One process per contiguous miss run. Absolute frame numbers keep motion fixed."""
    args = ["--full"] if full else ["--render", *map(str, indices)]
    env = dict(os.environ)
    env.setdefault("OMP_NUM_THREADS", "4")
    with sp.Popen(["./night", *args], cwd=work, env=env, stdout=sp.PIPE) as proc:
        try:
            for i in indices:
                rgb = proc.stdout.read(SIZE)
                if len(rgb) != SIZE:
                    raise RuntimeError(f"Incomplete RGB at frame {i}")
                emit(i, rgb)
            if proc.stdout.read(1) or proc.wait() != 0:
                raise RuntimeError("Unexpected renderer output or exit status")
        except BaseException:
            proc.kill()
            raise


def incremental(work, cache, staging, keys, emit):
    missing = []

    def redraw(i, rgb):
        key = bytes.fromhex(keys[i])
        with (staging / f"{i:03}.rgb").open("xb") as stream:
            stream.write(key)
            stream.write(checksum(key, rgb))
            stream.write(rgb)
        emit(i, rgb)

    # Keep only one hit in memory while the preceding gap is filled.
    first = 0
    for i, key in enumerate(keys):
        rgb = cached(cache / f"{i:03}.rgb", bytes.fromhex(key))
        if rgb is None:
            missing.append(i)
            continue
        if first < i:
            draw(work, range(first, i), redraw)
        emit(i, rgb)
        first = i + 1
    if first < len(keys):
        draw(work, range(first, len(keys)), redraw)
    return missing


def verify(movie):
    fields = "codec_name,width,height,avg_frame_rate,nb_frames,pix_fmt"
    info = sp.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=" + fields,
                            "-of", "json", str(movie)])
    if json.loads(info)["streams"] != [
        dict(codec_name="h264", width=WIDTH, height=HEIGHT, avg_frame_rate=f"{FPS}/1",
             nb_frames=str(COUNT), pix_fmt="yuv420p")
    ]:
        raise RuntimeError("Expected exactly one complete silent H.264 stream")


def encode(movie, produce):
    cmd = [
        "ffmpeg", "-nostdin", "-loglevel", "error", "-f", "rawvideo",
        "-video_size", f"{WIDTH}x{HEIGHT}", "-pix_fmt", "rgb24", "-framerate", str(FPS),
        "-i", "pipe:0", "-map", "0:v:0", "-an", "-vf",
        "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-threads", "4",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-movflags", "+faststart", str(movie)
    ]
    hashes = []
    with sp.Popen(cmd, stdin=sp.PIPE) as proc:
        def emit(i, rgb):
            if i != len(hashes) or len(rgb) != SIZE:
                raise RuntimeError("Out of order or incomplete frame")
            hashes.append(digest(rgb))
            proc.stdin.write(rgb)

        missing = produce(emit)
        proc.stdin.close()
        if proc.wait() != 0 or len(hashes) != COUNT:
            raise RuntimeError("Encoding failed")
    verify(movie)
    return missing, hashes


def render(data, lang, cache_root, output, *, full=False, plan=False):
    records = masks(data, lang)
    nodes = {name: digest(record) for name, record in records.items()}
    namespace = cache_root.resolve() / "night-v1"
    cache = namespace / lang
    if not full and (namespace.is_symlink() or cache.is_symlink()):
        raise ValueError("Cache namespace must be a private directory")
    if not plan and (namespace in output.resolve().parents or output.is_dir()):
        raise ValueError("Select a file outside the cache namespace")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        engine = build(work)
        (work / "glyphs.bin").write_bytes(b"".join(records.values()))
        if full:
            # No cache or dependency planner on the reference path.
            def reference(emit):
                draw(work, range(COUNT), emit, full=True)
                return list(range(COUNT))

            return publish(output, reference)

        text = sp.check_output(["./night", "--plan"], cwd=work, text=True)
        keys = frame_keys(text, engine, nodes)
        cache.mkdir(parents=True, mode=0o700, exist_ok=True)
        lock = os.open(cache, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            delta = changes(cache, nodes, engine)
            if plan:
                missing = [i for i, key in enumerate(keys)
                           if cached(cache / f"{i:03}.rgb", bytes.fromhex(key)) is None]
                return summary(missing, planned=True, **delta)

            with tempfile.TemporaryDirectory(dir=cache) as stage:
                staging = Path(stage)

                def produce(emit):
                    return incremental(work, cache, staging, keys, emit)

                def commit(hashes):
                    index = dict(engine=engine, nodes=nodes, keys=keys, rgb_sha256=hashes)
                    (staging / "index.json").write_text(json.dumps(index, indent=2) + "\n")
                    for entry in staging.glob("*.rgb"):
                        entry.replace(cache / entry.name)
                    (staging / "index.json").replace(cache / "index.json")

                return {**publish(output, produce, commit), **delta}
        finally:
            os.close(lock)


def summary(missing, **fields):
    return dict(redraw=len(missing), reuse=COUNT - len(missing),
                ranges=ranges(missing), **fields)


def publish(output, produce, commit=None):
    output = output.absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        movie = Path(tmp) / "result.mp4"
        missing, hashes = encode(movie, produce)
        if commit:
            commit(hashes)
        movie.replace(output)
    return summary(missing, rgb_sha256=hashes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=HERE / "example.json")
    parser.add_argument("--lang", choices=("ja", "en"), default="ja")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--full", action="store_true", help="reference render without cache")
    mode.add_argument("--plan", action="store_true", help="report misses without rendering")
    args = parser.parse_args()
    if not args.plan:
        if not args.output or args.output.suffix.lower() != ".mp4":
            parser.error("--output FILE.mp4 required")
        if args.output.resolve() == args.input.resolve() or args.output.is_dir():
            parser.error("Invalid output path")
    data = json.loads(args.input.read_text(encoding="utf-8"))
    report = render(data, args.lang, args.cache, args.output, full=args.full, plan=args.plan)
    if "rgb_sha256" in report:
        report["sequence_id"] = identity(report.pop("rgb_sha256"))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
