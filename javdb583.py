# -*- coding: utf-8 -*-
"""
四壳通用Python Spider - javdb583 (JavDB)
站点类型: JavDB 自建 Rails 站 (Cloudflare)
核心特征: 首页/分类/筛选/搜索可直接访问; 详情页提供磁力链接(BT), 无匿名在线直链
接口规范: 影视仓 type=3 十三标准接口
"""

import re
import json
import html as html_lib
import os
import urllib.parse

try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        def init(self, extend=""):
            pass
        def homeContent(self, filter):
            return {}
        def categoryContent(self, tid, pg, filter, extend):
            return {}
        def detailContent(self, ids):
            return {}
        def searchContent(self, key, quick, pg):
            return {}
        def playerContent(self, flag, id, vipFlags):
            return {}
        def getDependence(self):
            return ""
        def localProxy(self, param):
            return [404, "text/plain", ""]
        def destroy(self):
            pass
        def isVideoFormat(self, url):
            return False
        def getName(self):
            return ""
        def getApp(self):
            return ""
        def isManualVideo(self):
            return False

try:
    import requests
except Exception:
    requests = None


# 未成年关键词（铁律13：命中即跳过不返回）
JUVENILE_KEYWORDS = [
    "萝莉", "幼女", "少女", "童", "未成年", "teen", "loli", "schoolgirl",
    "小学生", "初中生", "高中生", "学生妹", "幼", "小女", "女童", "儿童",
    "young", "petite", "teenie", "underage", "minor",
    "ロリ", "女子高生", "中学生", "18歳未満", "JKGAL",
]


def _is_juvenile(text, ignore_bishoujo=False):
    """检测文本是否含未成年相关词，命中返回True（需跳过）
    ignore_bishoujo: 仅用于类别标签，豁免「美少女電影」等成人常规分类词
    """
    if not text:
        return False
    t = str(text).lower()
    if ignore_bishoujo:
        t = t.replace("美少女電影", "").replace("美少女", "")
    for kw in JUVENILE_KEYWORDS:
        if kw.lower() in t:
            return True
    return False


def _unescape(text):
    """HTML 实体解码"""
    if not text:
        return ""
    try:
        return html_lib.unescape(text)
    except Exception:
        return text.replace("&amp;", "&").replace("&quot;", '"').replace("&nbsp;", " ")


def _clean_text(text):
    """去标签 + 去实体 + 压缩空白"""
    if not text:
        return ""
    t = re.sub(r"<[^>]+>", "", text)
    t = _unescape(t).replace("\xa0", " ")
    t = re.sub(r"\s+", " ", t)
    return t.strip(" ,，|")


class Spider(BaseSpider):
    """四壳通用Spider - javdb583"""

    # 站点配置（extend 可覆盖 siteUrl / proxy / direct）
    # 主域用可直连的 584，避免影视仓端无代理时 583 超时导致空列表
    baseUrl = "https://javdb584.com"
    mirrorList = [
        "https://javdb584.com",
        "https://javdb585.com",
        "https://javdb586.com",
        "https://javdb583.com",
    ]
    header = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Cookie": "over18=1; locale=zh; list_mode=h; theme=auto",
    }

    # 分类列表（铁律7：一级分类完整；仅收录免登录可用入口）
    classList = [
        {"type_id": "1", "type_name": "全部"},
        {"type_id": "2", "type_name": "有碼"},
        {"type_id": "3", "type_name": "歐美"},
        {"type_id": "4", "type_name": "可播放"},
        {"type_id": "5", "type_name": "最新發布"},
        {"type_id": "6", "type_name": "中字可播放"},
        {"type_id": "7", "type_name": "含字幕"},
        {"type_id": "8", "type_name": "含短評"},
    ]

    # 分类 -> (路径, 默认查询参数)
    classMap = {
        "1": ("/", {"vft": "1", "vst": "2"}),
        "2": ("/censored", {"vft": "1", "vst": "2"}),
        "3": ("/western", {"vft": "1", "vst": "2"}),
        "4": ("/", {"vft": "4", "vst": "3"}),
        "5": ("/", {"vft": "1", "vst": "1"}),
        "6": ("/", {"vft": "5", "vst": "3"}),
        "7": ("/", {"vft": "2", "vst": "2"}),
        "8": ("/", {"vft": "3", "vst": "2"}),
    }

    # 影视仓标准筛选结构
    filters = {
        str(i): [
            {"n": "篩選", "v": [
                {"n": "全部", "v": "vft=1"},
                {"n": "可播放", "v": "vft=4"},
                {"n": "中字可播放", "v": "vft=5"},
                {"n": "含字幕", "v": "vft=2"},
                {"n": "含短評", "v": "vft=3"},
                {"n": "全部影片", "v": "vft=0"},
            ]},
            {"n": "排序", "v": [
                {"n": "磁鏈更新", "v": "vst=2"},
                {"n": "發布日期", "v": "vst=1"},
            ]},
        ]
        for i in range(1, 9)
    }

    # 列表卡片正则
    CARD_RE = re.compile(
        r'<div class="item">\s*'
        r'<a href="/v/([A-Za-z0-9_-]+)" class="box" title="([^"]*)"([\s\S]*?)</a>',
        re.S,
    )

    def __init__(self):
        self.rawSite = self.baseUrl
        self.siteUrl = self.baseUrl
        self.HOST = self.baseUrl
        self.extend = ""
        self.session = None
        self.opener = None

    # ==================== 工具方法 ====================

    def _get_session(self):
        if self.session is None and requests:
            self.session = requests.Session()
            self.session.headers.update(self.header)
            self.session.cookies.set("over18", "1")
        return self.session

    def _get_opener(self):
        """urllib 兜底：显式读取环境变量代理，避免 Windows 系统代理导致挂起"""
        if self.opener is None:
            import urllib.request
            proxy = (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
                     or os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or "")
            if proxy:
                handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
            else:
                handler = urllib.request.ProxyHandler({})
            self.opener = urllib.request.build_opener(handler)
        return self.opener

    def _http_get(self, url, timeout=10):
        """HTTP GET；失败时尝试备用镜像域名"""
        urls = [url]
        for mirror in self.mirrorList:
            if mirror.rstrip("/") != self.siteUrl.rstrip("/"):
                alt = url.replace(self.siteUrl, mirror, 1)
                if alt not in urls:
                    urls.append(alt)

        for u in urls:
            html = self._request_once(u, timeout)
            # 86字节的登录弹窗 JS，视为不可用
            if html and "<html" in html.lower():
                return html
        return ""

    def _request_once(self, url, timeout=10):
        sess = self._get_session()
        if sess:
            try:
                r = sess.get(url, timeout=timeout, allow_redirects=True)
                if r.status_code == 200 and r.text:
                    return r.text
            except Exception as e:
                print(f"[javdb583] requests GET error: {e}")
        try:
            import urllib.request
            req = urllib.request.Request(url, headers=self.header)
            with self._get_opener().open(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="ignore")
        except Exception as e:
            print(f"[javdb583] urllib GET error: {e}")
            return ""

    def _build_category_url(self, tid, pg, extend=None):
        """构造分类页 URL"""
        path, defaults = self.classMap.get(str(tid), self.classMap["1"])
        params = dict(defaults)
        if isinstance(extend, dict):
            for k in ("vft", "vst"):
                if extend.get(k) not in (None, ""):
                    params[k] = str(extend[k])
        pg = int(pg) if pg else 1
        if pg > 1:
            params["page"] = str(pg)
        query = urllib.parse.urlencode(params)
        return f"{self.siteUrl}{path}?{query}"

    def _parse_list_page(self, html):
        """
        解析列表/搜索页卡片
        返回: list of {vod_id, vod_name, vod_pic, vod_remarks}
        """
        results = []
        seen = set()
        for m in self.CARD_RE.finditer(html):
            vid, title_attr, block = m.group(1), m.group(2), m.group(3)
            if vid in seen:
                continue
            seen.add(vid)

            title_html_m = re.search(r'<div class="video-title">([\s\S]*?)</div>', block)
            title_html = title_html_m.group(1) if title_html_m else ""
            code_m = re.search(r"<strong>([^<]+)</strong>", title_html)
            code = _clean_text(code_m.group(1)) if code_m else ""

            name = _unescape(title_attr).strip() or _clean_text(title_html)
            if code and code not in name:
                name = code + " " + name

            # 铁律13：未成年相关条目跳过
            if _is_juvenile(name):
                continue

            pic_m = re.search(r'<div class="cover[^"]*">[\s\S]*?<img[^>]+src="([^"]+)"', block)
            pic = _unescape(pic_m.group(1)).strip() if pic_m else ""

            meta_m = re.search(r'<div class="meta">\s*([^<]+)', block)
            date = meta_m.group(1).strip() if meta_m else ""
            tags = [_clean_text(t) for t in re.findall(r'<span class="tag[^"]*"[^>]*>([^<]+)</span>', block)]
            tags = [t for t in tags if t]
            score_m = re.search(r"([\d.]+)分", block)

            remarks = " | ".join(x for x in [
                date,
                " ".join(tags[:2]),
                (score_m.group(1) + "分") if score_m else "",
            ] if x)

            results.append({
                "vod_id": vid,
                "vod_name": name,
                "vod_pic": pic,
                "vod_remarks": remarks,
            })
        return results

    def _parse_total_pages(self, html):
        """解析总页数；有省略号时给足翻页空间"""
        pages = [int(p) for p in re.findall(r'pagination-link[^>]*href="[^"]*page=(\d+)', html)]
        if "pagination-ellipsis" in html:
            return 999
        return max(pages) if pages else 1

    def _parse_detail_page(self, html, vid):
        """解析详情页元数据与磁力链接"""
        title_m = re.search(r'<h2 class="title is-4">([\s\S]*?)</h2>', html)
        title = _clean_text(title_m.group(1)) if title_m else ""
        code_m = re.search(r"<strong>([^<]+)</strong>", title_m.group(1)) if title_m else None
        code = _clean_text(code_m.group(1)) if code_m else ""

        cover_m = re.search(r'<img class="video-cover"[^>]+src="([^"]+)"', html)
        if not cover_m:
            cover_m = re.search(r'data-movie-detail-target="cover"[^>]+src="([^"]+)"', html)
        cover = _unescape(cover_m.group(1)).strip() if cover_m else ""

        info = {}
        panel_m = re.search(r'<nav class="panel movie-panel-info">([\s\S]*?)</nav>', html)
        if panel_m:
            for bm in re.finditer(
                r'<div class="panel-block[^"]*">\s*<strong>([^<:：]+)[:：]</strong>([\s\S]*?)</div>',
                panel_m.group(1),
            ):
                key = _clean_text(bm.group(1))
                val = _clean_text(bm.group(2)).replace(" ,", ",")
                if key and val:
                    info[key] = val

        # 磁力链接（含容量/日期标签）
        magnets = []
        seen_hash = set()
        for part in re.split(r'<div class="item\s+[^"]*"', html):
            if 'data-type="magnet"' not in part:
                continue
            mm = re.search(r'href="(magnet:\?[^"]+)"', part)
            if not mm:
                continue
            mag = _unescape(mm.group(1))
            bh = re.search(r"btih:([a-fA-F0-9]+)", mag)
            key = bh.group(1).lower() if bh else mag
            if key in seen_hash:
                continue
            seen_hash.add(key)
            size_m = re.search(r'<span class="meta">\s*([\d.]+[GMK]B[^<]*)', part)
            date_m = re.search(r'<span class="time">([^<]+)</span>', part)
            label = "磁鏈" + ((" " + size_m.group(1).strip()) if size_m else "")
            if date_m:
                label += " " + date_m.group(1).strip()
            label = re.sub(r"[$#]", "", label)
            magnets.append((label, mag))
        magnets = magnets[:20]

        play_from = ""
        play_url = ""
        if magnets:
            play_from = "JavDB磁鏈"
            play_url = "#".join(f"{label}${mag}" for label, mag in magnets)

        # 站点无剧情简介，用结构化元数据填充 vod_content
        content_parts = []
        for k in ("番號", "日期", "時長", "導演", "片商", "評分", "類別", "演員"):
            if info.get(k):
                content_parts.append(f"{k}：{info[k]}")
        content = " | ".join(content_parts)

        date_val = info.get("日期", "")
        score_m = re.search(r"([\d.]+)分", info.get("評分", ""))
        remarks_parts = [x for x in [
            date_val,
            ("含磁鏈" if magnets else ""),
            (score_m.group(1) + "分") if score_m else "",
        ] if x]

        return {
            "vod_id": vid,
            "vod_name": title,
            "vod_pic": cover,
            "vod_content": content,
            "vod_actor": info.get("演員", ""),
            "vod_director": info.get("導演", ""),
            "vod_year": date_val[:4] if len(date_val) >= 4 else "",
            "vod_area": "",
            "vod_remarks": " | ".join(remarks_parts),
            "vod_score": score_m.group(1) if score_m else "",
            "vod_play_from": play_from,
            "vod_play_url": play_url,
        }

    # ==================== 13标准接口 ====================

    def init(self, extend=""):
        """初始化，支持 ext 参数覆盖"""
        self.extend = extend if extend else ""
        if self.extend:
            try:
                ext = json.loads(self.extend) if isinstance(self.extend, str) else self.extend
                if ext.get("siteUrl"):
                    self.siteUrl = ext["siteUrl"]
                    self.HOST = self.siteUrl
                if ext.get("proxy"):
                    self.siteUrl = ext["proxy"]
                    self.HOST = self.siteUrl
                if ext.get("direct") is True:
                    self.siteUrl = self.baseUrl
                    self.HOST = self.baseUrl
            except Exception:
                pass

    def homeContent(self, filter=None):
        """首页：返回分类列表 + filters"""
        return {
            "class": self.classList,
            "filters": self.filters,
        }

    def categoryContent(self, tid, pg, filter=None, extend=None):
        """分类内容：返回五键 page/pagecount/limit/total/list"""
        pg = int(pg) if pg else 1
        url = self._build_category_url(tid, pg, extend)
        html = self._http_get(url)
        if not html:
            return {"page": pg, "pagecount": 1, "limit": 40, "total": 0, "list": []}

        vod_list = self._parse_list_page(html)
        pagecount = self._parse_total_pages(html)
        return {
            "page": pg,
            "pagecount": pagecount,
            "limit": 40,
            "total": pagecount * 40,
            "list": vod_list,
        }

    def detailContent(self, ids):
        """详情内容：ids 必须遍历"""
        if isinstance(ids, str):
            ids = [ids]

        vod_list = []
        for raw_id in ids:
            if not raw_id:
                continue
            vid = str(raw_id).strip()
            vid_m = re.search(r"/v/([A-Za-z0-9_-]+)", vid)
            if vid_m:
                vid = vid_m.group(1)
            url = f"{self.siteUrl}/v/{vid}"
            html = self._http_get(url)
            if not html:
                continue

            info = self._parse_detail_page(html, vid)
            # 铁律13：未成年相关条目跳过（类别标签豁免「美少女電影」成人常规分类）
            if _is_juvenile(info.get("vod_name", "")) or _is_juvenile(info.get("vod_content", ""), True):
                continue
            vod_list.append(info)

        return {"list": vod_list}

    def searchContent(self, key, quick=None, pg=None):
        """搜索内容：返回五键"""
        pg = int(pg) if pg else 1
        params = {"q": key}
        if pg > 1:
            params["page"] = str(pg)
        url = f"{self.siteUrl}/search?" + urllib.parse.urlencode(params)
        html = self._http_get(url)
        if not html:
            return {"page": pg, "pagecount": 1, "limit": 40, "total": 0, "list": []}

        vod_list = self._parse_list_page(html)
        pagecount = self._parse_total_pages(html)
        return {
            "page": pg,
            "pagecount": pagecount,
            "limit": 40,
            "total": pagecount * 40,
            "list": vod_list,
        }

    def playerContent(self, flag, id, vipFlags=None):
        """播放内容：本站提供 magnet 链接，直接透传给下游 BT 播放器"""
        header = {
            "User-Agent": self.header["User-Agent"],
            "Referer": self.siteUrl + "/",
        }
        return {
            "parse": 0,
            "jx": 0,
            "url": id,
            "header": header,
        }

    def getDependence(self):
        return ""

    def localProxy(self, param):
        """本地代理：代理站点封面/预览图（铁律8：非空壳）"""
        try:
            if not param or not isinstance(param, dict):
                return [404, "text/plain", ""]
            url = param.get("url", "")
            if not url or not (
                url.startswith(self.siteUrl)
                or "jdbstatic.com" in url
                or any(m in url for m in self.mirrorList)
            ):
                return [404, "text/plain", ""]

            sess = self._get_session()
            if sess:
                r = sess.get(url, timeout=15)
                return [r.status_code, r.headers.get("Content-Type", "image/jpeg"), r.content]
            import urllib.request
            req = urllib.request.Request(url, headers=self.header)
            with self._get_opener().open(req, timeout=15) as resp:
                return [
                    resp.status,
                    resp.headers.get("Content-Type", "image/jpeg"),
                    resp.read(),
                ]
        except Exception as e:
            print(f"[javdb583] localProxy error: {e}")
            return [500, "text/plain", str(e)]

    def destroy(self):
        if self.session:
            try:
                self.session.close()
            except Exception:
                pass
            self.session = None

    def isVideoFormat(self, url):
        if not url:
            return False
        u = url.lower()
        return u.startswith("magnet:") or any(
            ext in u for ext in [".m3u8", ".mp4", ".mkv", ".avi", ".flv", ".ts"]
        )

    def getName(self):
        return "javdb583"

    def getApp(self):
        return "javdb583"

    def isManualVideo(self):
        return False


# ==================== 本地测试入口 ====================
if __name__ == "__main__":
    sp = Spider()
    sp.init()
    print("=== homeContent ===")
    home = sp.homeContent()
    print(f"分类数: {len(home.get('class', []))}, filters: {len(home.get('filters', {}))}")

    print("\n=== categoryContent (tid=1, pg=1) ===")
    cat = sp.categoryContent("1", "1")
    print(f"page={cat['page']}, pagecount={cat['pagecount']}, limit={cat['limit']}, total={cat['total']}")
    print(f"列表数: {len(cat['list'])}")
    if cat["list"]:
        print(f"首个: {cat['list'][0]['vod_id']} | {cat['list'][0]['vod_name'][:50]}")

    print("\n=== detailContent ===")
    detail = {"list": []}
    if cat["list"]:
        detail = sp.detailContent([cat["list"][0]["vod_id"]])
        print(f"详情数: {len(detail['list'])}")
        if detail["list"]:
            d = detail["list"][0]
            print(f"标题: {d['vod_name'][:60]}")
            print(f"信息: {d['vod_content'][:120]}")
            print(f"播放源: {d['vod_play_from']}, 磁链条数: {len(d['vod_play_url'].split('#'))}")

    print("\n=== searchContent ===")
    search = sp.searchContent("BACJ-199")
    print(f"page={search['page']}, pagecount={search['pagecount']}, 列表数: {len(search['list'])}")

    print("\n=== playerContent ===")
    if detail["list"] and detail["list"][0]["vod_play_url"]:
        first_url = detail["list"][0]["vod_play_url"].split("$", 1)[1].split("#")[0]
        pc = sp.playerContent("JavDB磁鏈", first_url)
        print(f"parse={pc['parse']}, jx={pc['jx']}, url={pc['url'][:70]}...")

    sp.destroy()
    print("\n=== 测试完成 ===")
