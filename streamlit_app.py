"""
YouTube Trend Finder — Streamlit Web App
=========================================
A freemium web app that lets users find trending YouTube videos
by entering any domain/topic they're interested in.

Free tier  : Top 3 Shorts + Top 3 Regular Videos
Paid tier  : Full Top 6 Shorts + Top 6 Regular Videos + HTML export

Setup:
    1. pip install streamlit requests
    2. Create .streamlit/secrets.toml and add:
           YOUTUBE_API_KEY = "your_key_here"
           UPGRADE_URL = "https://your-gumroad-link.com"
    3. Run: streamlit run streamlit_app.py

Deploy (free):
    Push to GitHub → connect at share.streamlit.io → done!
"""

import streamlit as st
import requests
import re
from datetime import datetime, timezone

# ── Page config ────────────────────────────────────────────────
st.set_page_config(
    page_title="YouTube Trend Finder",
    page_icon="🎬",
    layout="wide",
)

# ── Load secrets ───────────────────────────────────────────────
API_KEY     = st.secrets.get("YOUTUBE_API_KEY", "")
UPGRADE_URL = st.secrets.get("UPGRADE_URL", "https://gumroad.com")

# ── Session state: paid status ─────────────────────────────────
# In production, replace with real auth (Gumroad webhook / Stripe session)
if "is_paid" not in st.session_state:
    st.session_state.is_paid = False

FREE_LIMIT = 3   # results shown to free users per section
PAID_LIMIT = 6   # results shown to paid users per section

# ══════════════════════════════════════════════════════════════
# Helper functions (same core logic as your Python script)
# ══════════════════════════════════════════════════════════════

def build_queries(domain: str) -> list[str]:
    """Generate search queries from user's domain input."""
    d = domain.strip()
    return [
        f"{d} shorts",
        f"best {d} tools 2026",
        f"{d} tutorial 2026",
        f"{d} tips and tricks",
        f"how to use {d}",
        f"{d} productivity",
        f"{d} automation",
        f"top {d} videos 2026",
    ]


def fetch_videos(queries: list[str], video_type: str) -> dict:
    video_meta = {}
    for query in queries:
        params = {
            "part": "id,snippet",
            "q": query,
            "type": "video",
            "videoDuration": video_type if video_type == "short" else "any",
            "maxResults": 50,
            "key": API_KEY,
            "relevanceLanguage": "en",
            "order": "viewCount",
        }
        resp = requests.get("https://www.googleapis.com/youtube/v3/search", params=params, timeout=10)
        data = resp.json()
        if "error" in data:
            st.error(f"YouTube API Error: {data['error']['message']}")
            return {}
        for item in data.get("items", []):
            vid_id = item["id"].get("videoId")
            if vid_id and vid_id not in video_meta:
                video_meta[vid_id] = {
                    "title":        item["snippet"]["title"],
                    "channel":      item["snippet"]["channelTitle"],
                    "published":    item["snippet"]["publishedAt"][:10],
                    "published_dt": datetime.fromisoformat(
                        item["snippet"]["publishedAt"].replace("Z", "+00:00")
                    ),
                    "description":  item["snippet"].get("description", "")[:200],
                }
    return video_meta


def get_video_stats(video_meta: dict) -> dict:
    ids = list(video_meta.keys())
    stats_map = {}
    for i in range(0, len(ids), 50):
        batch = ids[i:i+50]
        params = {
            "part": "statistics,contentDetails",
            "id": ",".join(batch),
            "key": API_KEY,
        }
        resp = requests.get("https://www.googleapis.com/youtube/v3/videos", params=params, timeout=10)
        for item in resp.json().get("items", []):
            vid_id = item["id"]
            stats    = item.get("statistics", {})
            duration = item.get("contentDetails", {}).get("duration", "")
            stats_map[vid_id] = {
                "views":    int(stats.get("viewCount",    0)),
                "likes":    int(stats.get("likeCount",    0)),
                "comments": int(stats.get("commentCount", 0)),
                "duration": duration,
            }
    return stats_map


def parse_duration_seconds(duration_str: str) -> int:
    match = re.match(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', duration_str)
    if not match:
        return 0
    return (int(match.group(1) or 0) * 3600 +
            int(match.group(2) or 0) * 60  +
            int(match.group(3) or 0))


def format_duration(duration_str: str) -> str:
    total = parse_duration_seconds(duration_str)
    if total == 0:
        return "N/A"
    h, rem = divmod(total, 3600)
    m, s   = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def format_number(n: int) -> str:
    if n >= 1_000_000:
        return f"{n/1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n/1_000:.0f}K"
    return str(n)


def apply_filters(video_meta: dict, stats_map: dict, is_shorts: bool,
                  min_views: int, year_filter: int, result_limit: int) -> list:
    cutoff = datetime(year_filter, 1, 1, tzinfo=timezone.utc)
    all_videos = []

    for vid_id, meta in video_meta.items():
        stats        = stats_map.get(vid_id, {})
        duration_sec = parse_duration_seconds(stats.get("duration", ""))
        if is_shorts and duration_sec > 60:
            continue
        if not is_shorts and duration_sec <= 60:
            continue
        all_videos.append({
            **meta, **stats,
            "id":           vid_id,
            "duration_fmt": format_duration(stats.get("duration", "")),
            "url": (f"https://www.youtube.com/shorts/{vid_id}"
                    if is_shorts else
                    f"https://www.youtube.com/watch?v={vid_id}"),
        })

    # Condition 1: min views
    c1 = [v for v in all_videos if v.get("views", 0) >= min_views]
    c1.sort(key=lambda x: x["views"], reverse=True)

    # Condition 2: year filter → top 15
    c2 = [v for v in c1 if v["published_dt"] >= cutoff][:15]

    # Condition 3: top N by comments
    c3 = sorted(c2, key=lambda x: x["comments"], reverse=True)[:result_limit]

    for i, v in enumerate(c3, 1):
        v["rank"] = i
    return c3


# ══════════════════════════════════════════════════════════════
# UI Rendering helpers
# ══════════════════════════════════════════════════════════════

def render_video_card(v: dict, is_shorts: bool, locked: bool = False):
    """Render a single video card using Streamlit components."""
    with st.container(border=True):
        if locked:
            st.markdown("### 🔒 Unlock with Pro")
            st.caption("Upgrade to see this result and more.")
            st.link_button("⚡ Upgrade to Pro", UPGRADE_URL, type="primary")
            return

        col1, col2 = st.columns([3, 1])
        with col1:
            st.markdown(f"**#{v['rank']} [{v['title']}]({v['url']})**")
            st.caption(f"📅 {v['published']}  •  📺 {v['channel']}")
        with col2:
            st.metric("👁️ Views",    format_number(v["views"]))

        c1, c2, c3 = st.columns(3)
        c1.metric("👍 Likes",    format_number(v["likes"]))
        c2.metric("💬 Comments", format_number(v["comments"]))
        if not is_shorts:
            c3.metric("⏱️ Duration", v["duration_fmt"])

        if v.get("description"):
            st.caption(v["description"][:180] + ("..." if len(v["description"]) > 180 else ""))

        st.link_button(
            "▶ Watch Short" if is_shorts else "▶ Watch Video",
            v["url"],
            type="secondary",
        )


def render_section(title: str, icon: str, badge: str,
                   results: list, is_shorts: bool, is_paid: bool):
    st.markdown(f"## {icon} {title} `{badge}`")

    if not results:
        st.warning("No videos matched the filters for this section. Try adjusting the filters in the sidebar.")
        return

    limit = PAID_LIMIT if is_paid else FREE_LIMIT
    shown = results[:limit]
    locked_count = len(results) - len(shown)

    cols = st.columns(2)
    for i, v in enumerate(shown):
        with cols[i % 2]:
            render_video_card(v, is_shorts)

    # Show locked cards for free users
    if not is_paid and locked_count > 0:
        st.markdown("---")
        st.markdown(f"### 🔒 {locked_count} more result{'s' if locked_count > 1 else ''} hidden")
        lock_cols = st.columns(2)
        for i in range(min(locked_count, 3)):
            with lock_cols[i % 2]:
                with st.container(border=True):
                    st.markdown("### 🔒 Pro Result")
                    st.caption("Upgrade to unlock all results.")
                    st.link_button("⚡ Upgrade to Pro", UPGRADE_URL, type="primary")


def generate_html_export(shorts: list, videos: list, domain: str) -> str:
    """Generate downloadable HTML report."""
    today = datetime.now().strftime("%B %d, %Y")

    def make_cards(results, is_shorts):
        cards = ""
        for r in results:
            desc = r.get("description", "") or ""
            summary = (desc[:150] + "...") if len(desc) > 150 else (desc or "Trending video.")
            duration_badge = f"<span>⏱️ {r['duration_fmt']}</span>" if not is_shorts else ""
            cards += f"""
            <div class="card">
              <div class="rank">#{r['rank']}</div>
              <div class="title">
                <a href="{r['url']}" target="_blank">{r['title']}</a>
                <span class="upload-date">📅 {r['published']}</span>
              </div>
              <div class="meta">
                <span>📺 {r['channel']}</span>
                <span>👁️ {format_number(r['views'])} views</span>
                <span>👍 {format_number(r['likes'])} likes</span>
                <span>💬 {format_number(r['comments'])} comments</span>
                {duration_badge}
              </div>
              <div class="summary">{summary}</div>
              <a class="watch-btn" href="{r['url']}" target="_blank">
                {'▶ Watch Short' if is_shorts else '▶ Watch Video'}
              </a>
            </div>"""
        return cards

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>Trending {domain} Videos</title>
  <style>
    *{{box-sizing:border-box;margin:0;padding:0}}
    body{{font-family:'Segoe UI',sans-serif;background:#0f0f0f;color:#e0e0e0;padding:24px}}
    h1{{text-align:center;font-size:1.6rem;color:#ff4444;margin-bottom:4px}}
    .subtitle{{text-align:center;color:#888;font-size:.9rem;margin-bottom:28px}}
    .section-header{{display:flex;align-items:center;gap:10px;font-size:1.2rem;font-weight:700;
      color:#fff;margin-bottom:18px;padding-bottom:10px;border-bottom:2px solid #ff4444;margin-top:40px}}
    .section-badge{{margin-left:auto;background:#2a2a2a;color:#888;font-size:.75rem;
      font-weight:500;padding:4px 10px;border-radius:20px}}
    .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:18px}}
    .card{{background:#1a1a1a;border-radius:12px;padding:18px;border:1px solid #2a2a2a;
      transition:border-color .2s;display:flex;flex-direction:column;gap:8px}}
    .card:hover{{border-color:#ff4444}}
    .rank{{font-size:.75rem;font-weight:700;color:#ff4444;text-transform:uppercase;letter-spacing:1px}}
    .title{{display:flex;flex-direction:column;gap:4px}}
    .title a{{font-size:1rem;font-weight:600;color:#fff;text-decoration:none;line-height:1.4}}
    .title a:hover{{color:#ff4444}}
    .upload-date{{font-size:.78rem;color:#ff9944;font-weight:600}}
    .meta{{display:flex;flex-wrap:wrap;gap:10px;font-size:.8rem;color:#888}}
    .summary{{font-size:.85rem;color:#aaa;line-height:1.5;border-left:3px solid #ff4444;padding-left:10px}}
    .watch-btn{{display:inline-block;margin-top:6px;padding:6px 14px;background:#ff4444;
      color:#fff;border-radius:6px;font-size:.8rem;font-weight:600;text-decoration:none;align-self:flex-start}}
    .watch-btn:hover{{background:#cc2222}}
  </style>
</head>
<body>
  <h1>🎬 Trending {domain} Videos</h1>
  <p class="subtitle">Shorts &amp; Regular Videos · Generated {today}</p>
  <div class="section-header">
    <span>⚡ Top Shorts</span>
    <span class="section-badge">≤ 60 seconds</span>
  </div>
  <div class="grid">{make_cards(shorts, True)}</div>
  <div class="section-header">
    <span>🎬 Top Regular Videos</span>
    <span class="section-badge">Any length</span>
  </div>
  <div class="grid">{make_cards(videos, False)}</div>
</body>
</html>"""


# ══════════════════════════════════════════════════════════════
# MAIN APP
# ══════════════════════════════════════════════════════════════

# ── Header ─────────────────────────────────────────────────────
st.title("🎬 YouTube Trend Finder")
st.caption("Discover trending YouTube Shorts & Videos in any domain — ranked by views & engagement.")

# ── Upgrade banner for free users ──────────────────────────────
if not st.session_state.is_paid:
    st.info(
        "🆓 **Free Plan** — Showing top 3 results per section. "
        f"[⚡ Upgrade to Pro]({UPGRADE_URL}) to unlock all 6 results, custom filters & HTML export.",
        icon="ℹ️",
    )
else:
    st.success("✅ **Pro Plan** — All features unlocked!", icon="⭐")

st.divider()

# ── Sidebar ─────────────────────────────────────────────────────
with st.sidebar:
    st.header("⚙️ Search Settings")

    domain = st.text_input(
        "🔍 Enter your domain / topic",
        placeholder="e.g. AI tools, fitness, personal finance...",
        help="Type any topic you want to find trending YouTube videos for.",
    )

    st.markdown("---")
    st.subheader("🎛️ Filters")

    min_views_label = st.select_slider(
        "Minimum Views",
        options=["100K", "500K", "1M", "2M", "5M"],
        value="1M",
    )
    min_views_map = {"100K": 100_000, "500K": 500_000, "1M": 1_000_000,
                     "2M": 2_000_000, "5M": 5_000_000}
    min_views = min_views_map[min_views_label]

    year_filter = st.selectbox(
        "Posted From Year",
        options=[2024, 2025, 2026],
        index=2,
        disabled=not st.session_state.is_paid,
        help="Pro only: filter by upload year.",
    )
    if not st.session_state.is_paid:
        st.caption("🔒 Year filter is a Pro feature.")
        year_filter = 2026

    st.markdown("---")

    # ── Pro unlock (demo toggle — replace with real auth) ───────
    st.subheader("🔑 Pro Access")
    license_key = st.text_input(
        "Enter license key",
        type="password",
        placeholder="xxxx-xxxx-xxxx",
        help="Get your license key after upgrading.",
    )
    if st.button("Unlock Pro", use_container_width=True):
        # In production: validate key against Gumroad/Stripe API
        if license_key == "DEMO-PRO-KEY":
            st.session_state.is_paid = True
            st.success("🎉 Pro unlocked!")
            st.rerun()
        else:
            st.error("Invalid key. Try DEMO-PRO-KEY for demo.")

    st.link_button("⚡ Get Pro License", UPGRADE_URL, use_container_width=True)

    st.markdown("---")
    search_btn = st.button("🔍 Find Trending Videos", type="primary", use_container_width=True)

# ── Main content ────────────────────────────────────────────────
if search_btn:
    if not domain.strip():
        st.warning("Please enter a domain or topic to search.")
        st.stop()

    if not API_KEY:
        st.error("YouTube API key not configured. Add it to .streamlit/secrets.toml")
        st.stop()

    queries = build_queries(domain)
    result_limit = PAID_LIMIT  # always fetch full 6, control display separately

    # ── Fetch Shorts ────────────────────────────────────────────
    with st.spinner(f"🔍 Searching YouTube Shorts for **{domain}**..."):
        shorts_meta  = fetch_videos(queries, "short")
        shorts_stats = get_video_stats(shorts_meta) if shorts_meta else {}
        final_shorts = apply_filters(shorts_meta, shorts_stats,
                                     is_shorts=True,
                                     min_views=min_views,
                                     year_filter=year_filter,
                                     result_limit=result_limit) if shorts_meta else []

    # ── Fetch Regular Videos ────────────────────────────────────
    with st.spinner(f"🎬 Searching regular YouTube videos for **{domain}**..."):
        videos_meta  = fetch_videos(queries, "any")
        videos_stats = get_video_stats(videos_meta) if videos_meta else {}
        final_videos = apply_filters(videos_meta, videos_stats,
                                     is_shorts=False,
                                     min_views=min_views,
                                     year_filter=year_filter,
                                     result_limit=result_limit) if videos_meta else []

    # ── Filter pipeline summary ──────────────────────────────────
    st.markdown(f"### 📊 Results for **{domain}**")
    m1, m2, m3 = st.columns(3)
    m1.metric("🔵 Condition 1", f"{min_views_label}+ views")
    m2.metric("🟡 Condition 2", f"Posted from {year_filter}")
    m3.metric("🟢 Condition 3", "Top 6 by comments")
    st.divider()

    # ── Render sections ─────────────────────────────────────────
    render_section("Top Shorts", "⚡", "≤ 60 seconds",
                   final_shorts, is_shorts=True, is_paid=st.session_state.is_paid)

    st.divider()

    render_section("Top Regular Videos", "🎬", "Any length",
                   final_videos, is_shorts=False, is_paid=st.session_state.is_paid)

    # ── HTML Export (Pro only) ───────────────────────────────────
    if st.session_state.is_paid and (final_shorts or final_videos):
        st.divider()
        st.subheader("📥 Export Results")
        html_output = generate_html_export(final_shorts, final_videos, domain)
        st.download_button(
            label="⬇️ Download HTML Report",
            data=html_output,
            file_name=f"trending_{domain.replace(' ', '_')}_videos.html",
            mime="text/html",
            type="primary",
        )
    elif not st.session_state.is_paid:
        st.divider()
        st.info(f"📥 **HTML Export** is a Pro feature. [Upgrade to download your results.]({UPGRADE_URL})")

else:
    # ── Empty state ──────────────────────────────────────────────
    st.markdown("""
    <div style="text-align:center; padding: 60px 20px; color: #666;">
        <div style="font-size: 4rem;">🎬</div>
        <h3 style="color: #888; margin-top: 16px;">Enter a topic and click Search</h3>
        <p>Try: <em>AI tools</em>, <em>personal finance</em>, <em>fitness</em>, <em>Python tutorials</em>...</p>
    </div>
    """, unsafe_allow_html=True)
