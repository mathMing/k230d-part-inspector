#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MVTec AD 多品类工业缺陷检测数据集与像素级 ground_truth 掩码下载脚本
---------------------------------------------------------------------
- 单品类 metal_nut: 优先使用 HuggingFace `MSherbinii/mvtec-ad-metal-nut`（自动回退 `bhanu6969/mvtec-ad`）
- 多品类 / all6 (`metal_nut,bottle,cable,capsule,pill,screw`): 使用 `bhanu6969/mvtec-ad`
- 默认同步下载 `ground_truth/` 像素级掩码（可通过 `--no-masks` 关闭），并在 `dataset_samples/mvtec_metal_nut/`
  保持 16 张精选演示样本与 `labels.csv`。
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import json
from pathlib import Path
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    import requests
    from requests.adapters import HTTPAdapter
except ImportError:
    requests = None
    HTTPAdapter = None

PRIMARY_METAL_NUT_REPO = "MSherbinii/mvtec-ad-metal-nut"
MULTI_CAT_REPO = "bhanu6969/mvtec-ad"
ALL6_CATEGORIES = ["metal_nut", "bottle", "cable", "capsule", "pill", "screw"]
USER_AGENT = "K230D-MVTec-Downloader/2.0"
_THREAD_LOCAL = threading.local()


def _get_session():
    if requests is None:
        return None
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.headers.update({"User-Agent": USER_AGENT})
        if HTTPAdapter is not None:
            adapter = HTTPAdapter(pool_connections=32, pool_maxsize=32)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
        _THREAD_LOCAL.session = sess
    return sess


def fetch_json(url: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_categories(raw: str) -> list[str]:
    text = (raw or "metal_nut").strip()
    if text.lower() == "all6":
        return list(ALL6_CATEGORIES)
    cats = [c.strip() for c in text.split(",") if c.strip()]
    return cats or ["metal_nut"]


def list_category_files(cat: str, with_masks: bool = True) -> tuple[str, list[tuple[str, str]]]:
    """查询 HuggingFace API，返回 (repo_id, [(rfilename, rel_path_under_cat), ...])。"""
    repos = (PRIMARY_METAL_NUT_REPO, MULTI_CAT_REPO) if cat == "metal_nut" else (MULTI_CAT_REPO,)
    last_err = None
    for repo in repos:
        api_url = f"https://huggingface.co/api/datasets/{repo}"
        try:
            meta = fetch_json(api_url)
            siblings = meta.get("siblings") or []
            targets = []
            prefix = f"{cat}/"
            for item in siblings:
                rfn = item.get("rfilename", "")
                if not rfn.lower().endswith(".png"):
                    continue
                if rfn.startswith(prefix):
                    rel = rfn[len(prefix):]
                elif repo == PRIMARY_METAL_NUT_REPO and (
                    rfn.startswith("train/") or rfn.startswith("test/") or rfn.startswith("ground_truth/")
                ):
                    rel = rfn
                else:
                    continue

                if rel.startswith("train/") or rel.startswith("test/") or (with_masks and rel.startswith("ground_truth/")):
                    targets.append((rfn, rel))
            if targets:
                return repo, sorted(targets, key=lambda x: x[1])
        except Exception as exc:
            last_err = exc
            print(f"[警告] 查询镜像 {repo} ({cat}) 失败: {exc}", file=sys.stderr)
    raise RuntimeError(f"无法获取 MVTec AD ({cat}) 文件列表: {last_err}")


def download_one(repo: str, rfilename: str, dst: Path, retries: int = 3) -> tuple[str, str]:
    if dst.exists() and dst.stat().st_size > 64:
        return "skipped", str(dst)

    dst.parent.mkdir(parents=True, exist_ok=True)
    encoded = urllib.parse.quote(rfilename, safe="/")
    url = f"https://huggingface.co/datasets/{repo}/resolve/main/{encoded}"
    tmp = dst.with_suffix(dst.suffix + ".part")

    last_err = None
    sess = _get_session()
    for attempt in range(1, retries + 1):
        try:
            if sess is not None:
                with sess.get(url, stream=True, timeout=60) as resp:
                    resp.raise_for_status()
                    with tmp.open("wb") as out:
                        for chunk in resp.iter_content(chunk_size=65536):
                            if chunk:
                                out.write(chunk)
            else:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=60) as resp, tmp.open("wb") as out:
                    shutil.copyfileobj(resp, out, length=65536)
            if tmp.stat().st_size < 64:
                raise IOError(f"文件体积异常 ({tmp.stat().st_size} B)")
            tmp.replace(dst)
            return "downloaded", str(dst)
        except Exception as exc:
            last_err = exc
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
            if attempt < retries:
                time.sleep(0.8 * attempt)
    raise RuntimeError(f"下载失败 {url}: {last_err}")


def export_curated_samples(dataset_root: Path, sample_dir: Path) -> list[dict]:
    """抽取 16 张精选 metal_nut 测试样本 (4 OK + 4 类缺陷各 3 张) 到 dataset_samples/mvtec_metal_nut/。"""
    sample_dir.mkdir(parents=True, exist_ok=True)
    for old_png in sample_dir.glob("*.png"):
        old_png.unlink()

    specs = [
        ("test/good", "good", "OK", 4, "mvtec_ok"),
        ("test/bent", "bent", "NG", 3, "mvtec_ng_bent"),
        ("test/color", "color", "NG", 3, "mvtec_ng_color"),
        ("test/flip", "flip", "NG", 3, "mvtec_ng_flip"),
        ("test/scratch", "scratch", "NG", 3, "mvtec_ng_scratch"),
    ]
    rows = []
    for rel_dir, subtype, label, count, prefix in specs:
        src_dir = dataset_root / rel_dir
        files = sorted(src_dir.glob("*.png"))
        if len(files) < count:
            raise RuntimeError(f"样本目录不足 {count} 张: {src_dir}")
        step = max(1, len(files) // count)
        picked = [files[min(len(files) - 1, i * step)] for i in range(count)]
        for idx, src in enumerate(picked, 1):
            name = f"{prefix}_{idx:02d}.png"
            shutil.copy2(src, sample_dir / name)
            rows.append({"filename": name, "subtype": subtype, "label": label})

    csv_path = sample_dir / "labels.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["filename", "subtype", "label"])
        writer.writeheader()
        writer.writerows(rows)
    return rows


def summarize_category(cat_dir: Path) -> dict:
    train_cnt = len(list((cat_dir / "train").rglob("*.png"))) if (cat_dir / "train").exists() else 0
    test_cnt = len(list((cat_dir / "test").rglob("*.png"))) if (cat_dir / "test").exists() else 0
    mask_cnt = len(list((cat_dir / "ground_truth").rglob("*.png"))) if (cat_dir / "ground_truth").exists() else 0
    return {"train": train_cnt, "test": test_cnt, "masks": mask_cnt, "images": train_cnt + test_cnt}


def main():
    project_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="下载 MVTec AD 多品类工业缺陷检测数据集与像素掩码")
    parser.add_argument("--categories", type=str, default="metal_nut", help="品类列表 (如 metal_nut,bottle,screw 或 all6)")
    parser.add_argument("--root-dir", type=Path, default=project_root / "datasets" / "mvtec_ad")
    parser.add_argument("--out-dir", type=Path, default=None, help="单品类兼容输出目录")
    parser.add_argument("--sample-dir", type=Path, default=project_root / "dataset_samples" / "mvtec_metal_nut")
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--with-masks", dest="with_masks", action="store_true", default=True)
    parser.add_argument("--no-masks", dest="with_masks", action="store_false")
    args = parser.parse_args()

    categories = parse_categories(args.categories)
    all_jobs = []
    cat_repos = {}
    for cat in categories:
        repo, targets = list_category_files(cat, with_masks=args.with_masks)
        cat_repos[cat] = repo
        cat_dir = args.out_dir if (args.out_dir is not None and len(categories) == 1) else (args.root_dir / cat)
        for rfn, rel in targets:
            all_jobs.append((repo, rfn, cat_dir / rel, f"{cat}/{rel}"))

    print(
        f"待同步品类: {categories} | 总文件数: {len(all_jobs)} | "
        f"含掩码: {'是' if args.with_masks else '否'} | 数据源: {cat_repos}",
        flush=True,
    )

    downloaded = 0
    skipped = 0
    errors = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {pool.submit(download_one, repo, rfn, dst): tag for repo, rfn, dst, tag in all_jobs}
        total = len(futs)
        done_cnt = 0
        for fut in as_completed(futs):
            tag = futs[fut]
            done_cnt += 1
            try:
                status, _ = fut.result()
                if status == "downloaded":
                    downloaded += 1
                else:
                    skipped += 1
                if done_cnt % 100 == 0 or done_cnt == total:
                    print(f"[{done_cnt:04d}/{total:04d}] 新下载 {downloaded}, 已跳过 {skipped}", flush=True)
            except Exception as exc:
                errors.append((tag, str(exc)))

    if errors:
        for tag, msg in errors[:10]:
            print(f"[错误] {tag}: {msg}", file=sys.stderr)
        raise RuntimeError(f"共有 {len(errors)} 个文件下载失败")

    tot_imgs = 0
    tot_masks = 0
    for cat in categories:
        cat_dir = args.out_dir if (args.out_dir is not None and len(categories) == 1) else (args.root_dir / cat)
        s = summarize_category(cat_dir)
        tot_imgs += s["images"]
        tot_masks += s["masks"]
        print(f"  - {cat:10s}: train={s['train']}, test={s['test']}, masks={s['masks']}", flush=True)
    print(f"MVTec AD 同步完成: 图像总计 {tot_imgs} 张, 像素级掩码 {tot_masks} 张", flush=True)

    if "metal_nut" in categories and args.sample_dir is not None:
        mn_dir = args.out_dir if (args.out_dir is not None and len(categories) == 1) else (args.root_dir / "metal_nut")
        curated = export_curated_samples(mn_dir, args.sample_dir)
        print(f"已刷新 {len(curated)} 张 Web 测试样本至: {args.sample_dir}", flush=True)


if __name__ == "__main__":
    main()
