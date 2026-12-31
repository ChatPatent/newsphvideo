#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
从微信客户端「视频号 → 分享 → 复制链接」得到的 sph 分享链接重建本账号视频目录。

链路（全程不用网页版视频号后台）：
  微信客户端视频号分享链接 https://weixin.qq.com/sph/xxx
    -> 下载器 /api/resolve 解析（免登录，服务端自动重解析解决 24h 过期）
    -> 得到 finder.video.qq.com 直链 + 完整 meta（时长/封面/作者/时间）
    -> 写入加密目录 data/list.enc 与分桶直链 data/links/*.enc
    -> 下载封面到 assets/covers/

用法：
  python rebuild_from_shares.py shares.txt
    shares.txt 每行一条分享链接（可整段分享文案，自动识别 sph/xxx）
  直链过期时重跑本脚本即可刷新（sph 分享链接永久有效）。
"""
import base64, hashlib, zlib, json, os, sys, time, re, urllib.request
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SITE = os.path.dirname(os.path.abspath(__file__))
DL_BASE = "https://wbapp-7rabo0mfcbyzpbg7q9e24h.app.workbuddy.host"
SC = "sharecode=3EIYYR7CBB"
HDR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0",
    "Content-Type": "application/json",
    "Referer": f"{DL_BASE}/?{SC}",
}
ITER = 210000
PWD_MAIN = "video4share"  # 主站口令，仅在内存使用
FIXED_SALT = bytes.fromhex("4c1d937166c57a15ae9f25df43496699")  # 全站统一 salt，前端用 list.enc 派生的 CK 解所有桶
CAT = "专利评估与交易谈判"

def enc_bytes(plain_obj, pwd):
    raw = json.dumps(plain_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    comp = zlib.compress(raw)
    salt = FIXED_SALT; iv = os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", pwd.encode(), salt, ITER, dklen=32)
    ct = AESGCM(key).encrypt(iv, comp, None)
    return base64.b64encode(salt + iv + ct).decode("ascii")

def dec_file(path, pwd=PWD_MAIN):
    raw = base64.b64decode(open(path, "rb").read().decode().strip())
    key = hashlib.pbkdf2_hmac("sha256", pwd.encode(), raw[:16], ITER, dklen=32)
    p = AESGCM(key).decrypt(raw[16:28], raw[28:], None)
    if p[:1] == b"x":
        try: p = zlib.decompress(p)
        except Exception: pass
    return json.loads(p.decode("utf-8"))

def bucket_of(s):
    h = 0
    for i in range(len(s)):
        h = (h * 31 + ord(s[i])) & 0xffffffff
    return format(h % 16, "x")

def api_post(path, data):
    r = urllib.request.Request(DL_BASE + path + "?" + SC,
                               data=json.dumps(data).encode(), headers=HDR)
    return json.loads(urllib.request.urlopen(r, timeout=30).read().decode("utf-8", "ignore"))

def api_get(path):
    r = urllib.request.Request(DL_BASE + path + ("&" if "?" in path else "?") + SC,
                               headers=HDR)
    return json.loads(urllib.request.urlopen(r, timeout=30).read().decode("utf-8", "ignore"))

def extract_sids(text):
    return list(dict.fromkeys(re.findall(r"weixin\.qq\.com/sph/([A-Za-z0-9_-]+)", text)))

def resolve(sids):
    urls = ["https://weixin.qq.com/sph/" + s for s in sids]
    d = api_post("/api/resolve", {"text": "\n".join(urls), "prefer": "auto", "cookie": ""})
    ids = [j["id"] for j in d.get("jobs", [])]
    for _ in range(30):
        res = api_get("/api/jobs?" + "&".join("id=" + i for i in ids))
        jobs = res.get("jobs", [])
        if jobs and all(j["state"] in ("done", "error") for j in jobs):
            return {j["sid"]: j for j in jobs}
        time.sleep(2)
    return {}

def main():
    inp = sys.argv[1] if len(sys.argv) > 1 else "shares.txt"
    text = open(inp, encoding="utf-8").read()
    sids = extract_sids(text)
    if not sids:
        print("未找到 sph 分享链接"); return
    print("解析", len(sids), "条:", sids)
    jobs = resolve(sids)

    # 读现有 list.enc 与 links 桶
    lst = dec_file(os.path.join(SITE, "data/list.enc"))
    items = []  # 只保留本账号真实视频，清掉照搬来的过期数据
    by_sid = {}
    links = {}  # 直链桶重建，只含本账号当前解析出的视频

    # 应用：sid 作为 id，写直链 + 元数据
    added = 0
    for sid, j in jobs.items():
        if j.get("state") != "done" or not j.get("direct_url"):
            print("跳过(未解析成功):", sid, j.get("state"), j.get("error")); continue
        m = j.get("meta") or {}
        st = m.get("stream") or {}
        dur = int(st.get("duration") or 0)
        dur_fmt = st.get("duration_fmt") or (f"{dur//60}:{dur%60:02d}" if dur else "")
        author = m.get("author") or "专利评估交易谈判"
        desc = (m.get("description") or "").strip().replace("\n", " ")
        title = desc[:22] if desc else (author + " · " + sid)
        ct = m.get("create_time")
        pub = time.strftime("%Y-%m-%d %H:%M", time.localtime(ct)) if ct else ""
        cover_url = m.get("cover_url") or ""

        item = {
            "id": sid, "title": title, "titleEn": "", "category": CAT,
            "lang": "中文", "publish": pub,
            "duration": f"约 {round(dur/60)} 分钟" if dur else "",
            "video": "", "transcript": "", "cover": f"assets/covers/{sid}.jpg",
            "tags": ["专利评估", "交易谈判"], "objectId": "",
            "createTime": str(ct) if ct else "", "scriptKind": "",
            "shareUrl": f"https://weixin.qq.com/sph/{sid}",
            "durationSec": dur, "durationFmt": dur_fmt, "author": author,
        }
        # 替换或追加
        idx = next((i for i, x in enumerate(items) if x.get("id") == sid), None)
        if idx is None:
            items.insert(0, item); added += 1
        else:
            items[idx] = item
        links[sid] = j["direct_url"]
        # 下载封面
        if cover_url:
            try:
                r = urllib.request.urlopen(urllib.request.Request(cover_url, headers={"User-Agent": HDR["User-Agent"]}), timeout=20)
                data = r.read()
                if len(data) > 500:
                    open(os.path.join(SITE, "assets/covers", sid + ".jpg"), "wb").write(data)
            except Exception as e:
                print("封面下载失败", sid, str(e)[:60])
        print("OK", sid, "|", title, "|", dur_fmt, "| 直链", len(j["direct_url"]))

    # 写回 list.enc
    lst["items"] = items
    lst["count"] = len(items)
    lst["v"] = 1
    open(os.path.join(SITE, "data/list.enc"), "wb").write(
        enc_bytes(lst, PWD_MAIN).encode("ascii"))
    # 按 16 桶重写 links
    buckets = {}
    for k, v in links.items():
        buckets.setdefault(bucket_of(k), {})[k] = v
    for b in "0123456789abcdef":
        open(os.path.join(SITE, "data/links", b + ".enc"), "wb").write(
            enc_bytes({"v": 1, "links": buckets.get(b, {})}, PWD_MAIN).encode("ascii"))
    print("完成：目录", len(items), "条，直链", len(links), "条，新增", added)

if __name__ == "__main__":
    main()
