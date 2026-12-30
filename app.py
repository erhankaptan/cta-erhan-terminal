"""
CTA ERHAN TERMİNALİ — app.py (v22 - KARAR MOTORU + LOG + KOYU TEMA)
"""

import streamlit as st
import json
import sqlite3
import html as _html
from pathlib import Path
from datetime import datetime, timezone
import streamlit.components.v1 as components
from merkez_heartbeat import merkez_health_banner_html

# EKLENEN (2026-11-27, Reis'in "CTA ERHAN yenilenirken sayfa beyaz
# cakiyor/flas gibi oluyor, digerleri (CBOE/Enerji) gibi olsun" talebi):
# ENERJI ve CBOE terminallerinde AYNI sikayet icin kullanilan AYNI cozum --
# streamlit_autorefresh, Streamlit'in kendi ic script-rerun/DOM-diff
# mekanizmasini tetikler (tarayicinin GERCEK bir sayfa navigasyonu/reload'u
# DEGIL) -- bu yuzden beyaz flas olmaz, sadece degisen degerler guncellenir.
# Paket yoksa (henuz kurulmadiysa) eski (ama calisan) tam-sayfa reload'a
# geri dusuluyor -- YENI bir esik/sure ICAT EDILMEDI, ayni 60sn kullanildi.
try:
    from streamlit_autorefresh import st_autorefresh
    HAS_AUTOREFRESH = True
except Exception:
    HAS_AUTOREFRESH = False

st.set_page_config(
    page_title="CTA ERHAN Terminali",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# BIRLESTIRME (2026-12-12, Reis talebi -- "PANO dahil hala ~2cm yukari
# cekebilecegin yer var"): asagidaki 4 ayri st.markdown(<style>...) cagrisi
# (harici styles.css + h3 rengi + st.metric kutulari + kirmizi ilerleme
# cubugu gizleme) HERBIRI gorunur icerik TASIMASA bile, Streamlit her
# birini kendi .element-container'inda ayri bir "bos" blok olarak
# render ediyor ve aralarinda varsayilan dikey bosluk (~16px) birakiyor --
# 4 ayri cagri x 16px = PANO'nun gereksiz yere ~64px daha asagidan
# baslamasina yol aciyordu. ICERIK/CSS KURALLARI HIC DEGISMEDI, sadece
# hepsi TEK bir st.markdown cagrisinda birlestirildi (tek bos blok =
# tek 16px bosluk).
_css_path = Path(__file__).parent / "styles.css"
_harici_css = _css_path.read_text(encoding="utf-8") if _css_path.exists() else ""

st.markdown(
    f"""
    <style>
    {_harici_css}

    /* DUZELTME (2026-12-08, 12. tur, Reis talebi): ana panodaki bolum
       basliklari (CTA RADARI, TICKMILL YORUMLARI, KARAR MOTORU, COT
       RAPORU, WAYNE PROTOKOLU, X ANALIZLERI) -- hepsi "### ..." (h3)
       olarak yaziliyor -- turkuaz yapildi. */
    [data-testid="stMain"] h3 {{
        color: #00E5FF !important;
    }}
    [data-testid="stMain"] h3 .cta-code-white {{
        color: #FFFFFF !important;
    }}

    /* DUZELTME (2026-12-08, 18. tur, Reis talebi): KARAR MOTORU / COT
       RAPORU icindeki st.metric kutulari (COT/Radar/Tickmill/Trend,
       Yon/Momentum/Konsensus, Net-OI Senaryosu/Kullanilan Oncelik/COT
       Skoruna Katki) -- basliklar (label) sari ve buyuk, icindeki deger
       (value) kucuk ve beyaz kalacak sekilde; kutularin kendisi de buna
       gore kucultuldu. */
    [data-testid="stMain"] [data-testid="stMetric"] {{
        background-color: rgba(255,255,255,0.03);
        border: 1px solid rgba(0,229,255,0.25);
        border-radius: 6px;
        padding: 6px 10px !important;
    }}
    [data-testid="stMain"] [data-testid="stMetricLabel"],
    [data-testid="stMain"] [data-testid="stMetricLabel"] * {{
        color: #FFC107 !important;
        font-size: 16px !important;
        font-weight: 800 !important;
    }}
    /* DUZELTME (2026-12-12, Reis'in "Dealer/Interm. (Trader S...) ve
       Asset Manager (Spread/...) basliklari '...' ile kesiliyor" bulgusu):
       Streamlit'in st.metric() basligi varsayilan olarak tek satir +
       text-overflow:ellipsis ile kesiyor -- metin/etiket HIC DEGISMEDI,
       sadece tasmasina (iki satira sarmasina) izin verildi ki tam metin
       okunabilsin. Kisa basliklar (orn. "Leveraged Funds (Spread)")
       zaten tek satira sigdigi icin bu degisiklik onlari ETKILEMEZ. */
    [data-testid="stMain"] [data-testid="stMetricLabel"] p {{
        white-space: normal !important;
        overflow: visible !important;
        text-overflow: clip !important;
        line-height: 1.25 !important;
    }}
    [data-testid="stMain"] [data-testid="stMetricValue"],
    [data-testid="stMain"] [data-testid="stMetricValue"] * {{
        color: #FFFFFF !important;
        font-size: 17px !important;
        font-weight: 700 !important;
    }}

    /* NOT (2026-12-08, 17. tur, Reis talebi): KARAR MOTORU + COT RAPORU
       artik CSS margin-top hack'i ile degil, gercek yapisal degisiklikle
       (asagida ayri bir sutun olmaktan cikarip sayfanin en ustune, tam
       genislikte tasinarak) en yukariya alindi. Burada sadece otomatik
       yenileme (kirmizi) ilerleme cubugu gizleniyor. */
    [data-testid="stDecoration"] {{
        display: none !important;
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

# ============================================================
# YOLLAR
# ============================================================
PROJECT_ROOT = Path(__file__).parent.resolve()
DATA_DIR = PROJECT_ROOT / "data"
TWEETS_DIR = DATA_DIR / "tweets"
ANALYSIS_DIR = DATA_DIR / "analysis"
RSS_DIR = DATA_DIR / "rss"
SNAPSHOTS_DIR = DATA_DIR / "snapshots"
COT_DB = DATA_DIR / "evidence.db"


def load_json_files(folder, pattern):
    if not folder.exists():
        return []
    items = []
    seen = set()
    for fp in sorted(folder.glob(pattern)):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                for item in data:
                    tid = item.get("id") or item.get("tweet_id") or item.get("guid") or str(hash(str(item)))
                    if tid not in seen:
                        seen.add(tid)
                        items.append(item)
        except Exception:
            continue
    return items


def load_synthesis_snapshot():
    f = SNAPSHOTS_DIR / "latest.json"
    if not f.exists():
        return {}
    try:
        with open(f, "r", encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return {}


def load_cot_for_product(product):
    if not COT_DB.exists():
        return []
    try:
        with sqlite3.connect(str(COT_DB)) as conn:
            conn.row_factory = sqlite3.Row
            # DUZELTME (2026-10-27, Reis'in "Karar Motoru: ES hep eski COT
            # raporunu gosteriyor" raporu sonrasi): ORDER BY YOKTU -- SQLite
            # siralama belirtilmeden satirlari ekleme (rowid) sirasina gore
            # donduruyordu, yani haftalardir EN ESKI kayit (orn. 22 Eylul) hep
            # basta geliyordu ve asagidaki next(...) onu seciyordu. CFTC/MERKEZ
            # veri kaynaklari TAZEYDI (dogrulandi), sorun sadece bu siralamaydi.
            rows = conn.execute(
                "SELECT * FROM evidence WHERE source_type = 'COT' AND product = ? "
                "ORDER BY published_at DESC",
                (product.upper().strip(),)
            ).fetchall()
            results = []
            for row in rows:
                d = dict(row)
                if d.get("metadata_json"):
                    try:
                        d["metadata"] = json.loads(d["metadata_json"])
                    except Exception:
                        d["metadata"] = {}
                results.append(d)
            return results
    except Exception:
        return []


# ============================================================
# ÜRÜN KATEGORİLERİ
# ============================================================
# DUZELTME (2026-12-07, Reis'in sidebar talebi): sira artik Endeksler /
# Metaller / Enerji / Dovizler / Faizler / Tahillar (Reis'in verdigi sira).
product_categories = {
    "Endeksler":  ["ES", "NQ", "YM", "RTY", "NK", "MSCI_EM", "MSCI_EAFE"],
    "Metaller":   ["GC", "SI", "HG", "PL", "PA"],
    "Enerji":     ["CL", "NG", "HO", "RB", "BZ"],
    "Dövizler":   ["DXY", "6E", "6J", "6B", "6A", "6C", "6N", "6S"],
    "Faizler":    ["ZT", "ZF", "ZN", "ZB", "UB", "UWB", "SR1", "SR3", "ZQ"],
    "Tahıllar":   ["ZC", "ZS", "ZL", "ZM", "ZW", "KE"],
}

product_names = {
    "ES": "S&P 500 E-mini", "MES": "Micro S&P 500",
    "NQ": "Nasdaq 100 E-mini", "MNQ": "Micro Nasdaq 100",
    "RTY": "Russell 2000 E-mini", "YM": "Dow E-mini",
    "CL": "Ham Petrol", "MCL": "Micro Ham Petrol", "NG": "Doğal Gaz",
    "GC": "Altın", "MGC": "Micro Altın", "SI": "Gümüş", "HG": "Bakır", "PL": "Platin",
    "6E": "Euro FX", "6J": "Japon Yeni", "6B": "İngiliz Sterlini",
    "6A": "Avustralya Doları", "6C": "Kanada Doları", "6S": "İsviçre Frangı",
    "ZC": "Mısır", "ZS": "Soya Fasulyesi", "ZW": "Buğday", "ZL": "Soya Yağı", "ZM": "Soya Küspesi",
    "NK": "Nikkei 225",
    "MSCI_EM": "MSCI Emerging Markets",
    "MSCI_EAFE": "MSCI EAFE",
    "ZT": "2Y Note", "ZF": "5Y Note", "ZN": "10Y Note", "ZB": "30Y Bond",
    "UB": "Ultra Bond", "UWB": "Ultra 10Y", "SR1": "SOFR 1M", "SR3": "SOFR 3M",
    "ZQ": "Fed Funds",
    "6N": "Yeni Zelanda Doları",
    "DXY": "US Dollar Index",
    "HO": "Kalorifer Yakıtı", "RB": "Benzin RBOB", "BZ": "Brent Petrol",
    "PA": "Paladyum",
    "KE": "Buğday (HRW)",
}

# EKLENDI (2026-12-16, Reis talebi -- "izleme listesinde hem COT hem GEX
# verisi olan ürünleri sarı yıldızla göreyim"): MERKEZ'in cme_gex.json
# çıktısında CANLI DOĞRULANMIŞ (bugün, piyasa açıkken) 19 ürün -- Reis'in
# kendi haftalık COT rapor listesiyle birebir örtüşen kısım. UYDURULMADI --
# bu session'da canlı JSON dump'ıyla tek tek doğrulanan liste birebir
# aktarıldı. "DX" (merkez'in kendi anahtarı) burada "DXY" (cta-erhan'ın
# kendi kodu) olarak yazılır -- ikisi aynı ürün (bkz. gex_loader.py
# _SYMBOL_ALIASES). Zaman içinde IBKR tarafında başka ürünler de
# çözülürse bu liste GÜNCELLENMELİ, ama o güncelleme de yine CANLI
# doğrulamaya dayanmalı, tahmine değil.
FULL_DATA_CODES = {
    "YM", "ES", "MES", "NQ", "MNQ", "RTY",
    "CL", "MCL", "BZ", "RB", "HO", "NG",
    "DXY", "6S",
    "ZC", "ZS", "ZW", "ZL", "ZM",
}

TRACKED_CODES = set()
for _cat_list in product_categories.values():
    TRACKED_CODES.update(_cat_list)

TRACKED_CODES.update({"MES", "MNQ", "MCL", "MGC", "M2K", "MYM"})

COT_ALIASES = {
    "SPX500", "NAS100", "US10Y", "XAUUSD", "XAGUSD", "UKOIL",
    "EURUSD", "GBPUSD", "USDJPY", "NZDUSD",
    "MES", "MNQ", "MCL", "MGC", "M2K", "MYM",
}

EGZOTIK = {
    "TZT1", "QS1", "XB1", "HO1", "LA1", "LN1", "MXCN",
    "CSI1000", "SH000905", "SHSN300", "XIN9I", "HSBIO",
    "VVIX", "CIBR", "CNXT", "AGI", "OPEN", "NBIS",
    "SAP", "HUBS", "WDAY", "TEAM", "MRVL",
    "CRM", "CSCO", "NOW", "LULU", "CRWD",
}

# ============================================================
# SIDEBAR
# ============================================================
# DUZELTME (2026-12-07, Reis'in talebi: "urun secimini kaldiracagiz
# yerine yakip listesi koyacagiz, kategori alt basliklariyla tek liste,
# scroll birakirsin, fiyat + gunluk degisim renkli eklensin, sistem
# siniri/salt okunur yazisi kaldirilsin"): eski 2 adet selectbox (Kategori
# + Urun) kaldirildi -- yerine kategori alt-basliklariyla tek, kaydirilan
# (Streamlit sidebar icerik tasarsa zaten otomatik scroll olur, custom
# scroll kutusu ICAT EDILMEDI) bir liste: her satir urun adi + MERKEZ'in
# historical_bars.json'undan (bkz. sources/price_loader.py) okunan son
# fiyat + gunluk degisim yuzdesi (yesil/kirmizi). Secili urun session_
# state'te tutulur, satirina tiklamak onu secer (buton = secim mekanizmasi).
from sources.price_loader import get_price_data
from sources.gex_loader import get_gex_data

if "selected_product" not in st.session_state:
    st.session_state["selected_product"] = next(iter(product_categories.values()))[0]

with st.sidebar:
    # DUZELTME (2026-12-07, Reis'in 2. tur geri bildirimi): secili urun butonu
    # artik Streamlit'in varsayilan kirmizi "primary" rengi DEGIL -- turkuaz
    # cercevelendirilmis yumusak bir vurgu. Fiyatin kendisi de (sadece % degil)
    # yon rengine (yesil/kirmizi) gore boyaniyor. Yazi boyutlari buyutuldu.
    # Urun listesi artik sabit yukseklikli, kendi icinde kaydirilan bir
    # st.container(height=...) icinde -- sayfa/sidebar basligi (CTA ERHAN,
    # secili urun basligi) SABIT kalir, sadece urun listesi kaydirilir.
    # DUZELTME (2026-12-07, 4. tur): secili urun butonunda Streamlit'in
    # "primary" kind'inin kirmizi temasi CSS ile bir turlu tam bastirilamadi
    # (tema degiskenleri/box-shadow farkli surumlerde farkli calisiyor) --
    # bu yuzden ARTIK "primary" kind hic kullanilmiyor, TUM butonlar
    # "secondary" ve metni her zaman turkuaz. Secili urun, onune "●"
    # eklenerek ve kalin/parlak turkuaz yapilarak ayirt ediliyor (kirmizi
    # tamamen devre disi). Urun kodu + fiyat + yuzde yazi boyutlari
    # buyutuldu, kategori ara basliklari da buyutuldu.
    # DUZELTME (2026-12-07, 5. tur): onceki CSS secicileri (button[kind=...],
    # button p) bu Streamlit surumunde TUTMADI -- ekran goruntusunde butonlar
    # beyaz/acik arka planli, metin neredeyse gorunmez cikti. Bu sefer cok
    # daha agresif/kapsayici bir yaklasim: sidebar icindeki HER seyin arka
    # plani once toptan saydam yapiliyor, SONRA sadece butonlara acik bir
    # cerceve ve (hangi etikette olursa olsun, * ile) turkuaz metin rengi
    # zorla veriliyor. Boylece DOM yapisinin tam olarak nasil oldugu onemsiz
    # hale geliyor.
    # DUZELTME (2026-12-08, 7. tur): GERCEK SEBEP bulundu -- TUM onceki CSS
    # denemelerim "div[data-testid=stSidebar] ..." diye basliyordu (etiket
    # adi "div" ile sinirlandirilmis). Streamlit'in sidebar'i aslinda bir
    # <section data-testid="stSidebar"> (DIV DEGIL) -- bu yuzden "div[...]"
    # hicbir zaman eslesmedi, tum kurallarim sessizce devre disi kaldi!
    # (app.py'nin kendi styles.css'i bunu dogru yapmis, "[data-testid=...]"
    # seklinde etiket belirtmeden kullanmis, o yuzden O calisiyordu.)
    # Simdi etiket kisitlamasi TAMAMEN kaldirildi.
    st.markdown(
        """
        <style>
        [data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"] {
            background-color: rgba(255,255,255,0.04) !important;
            border: 1px solid rgba(0,229,255,0.35) !important;
        }
        [data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"] * {
            color: #00E5FF !important;
            font-size: 17px !important;
            font-weight: 700 !important;
            opacity: 1 !important;
        }
        /* DUZELTME (2026-12-08, 8. tur): buton uzerine gelince cikan tooltip
           (help=...) sidebar'in DISINDA, ayri bir "portal" katmaninda
           render ediliyor -- yukaridaki [data-testid="stSidebar"] ile
           kapsanan kurallar ona hic ulasmiyordu, metin beyaz zeminde beyaz
           kaliyordu. Portal'i genel olarak hedefleyip koyu zemin + okunur
           metin zorlaniyor. */
        [data-testid="portal"] {
            background-color: #1a1a1a !important;
        }
        [data-testid="portal"] * {
            background-color: #1a1a1a !important;
            color: #E0E0E0 !important;
        }
        /* DUZELTME (2026-12-08, 11. tur): "portal" testid'i tutmadi --
           BaseWeb tooltip'leri genelde role="tooltip" veya
           data-baseweb="tooltip" ile isaretlenir, bunlari da genis bir
           agla hedefliyoruz (portal'in disinda, document.body'ye
           dogrudan baglanmis olabilirler). */
        [role="tooltip"], [role="tooltip"] *,
        [data-baseweb="tooltip"], [data-baseweb="tooltip"] *,
        [data-baseweb="popover"], [data-baseweb="popover"] *,
        div[id^="tooltip-"], div[id^="tooltip-"] * {
            background-color: #1a1a1a !important;
            color: #E0E0E0 !important;
            border-color: #1E4FA8 !important;
        }
        /* DUZELTME (2026-12-08, 10. tur): Streamlit'in HTML sanitize edicisi
           inline style="color:... !important" yazilan span'lardan TUM color
           bildirimini siliyor (DevTools'ta dogrulandi: font-weight/font-size
           kaldi ama color hic yoktu). Bu yuzden fiyat/yuzde renkleri CSS
           class'i ile veriliyor -- <style> blogu sanitize edilmiyor.
        */
        [data-testid="stSidebar"] .cta-up   { color: #00E676 !important; }
        [data-testid="stSidebar"] .cta-down { color: #FF3B3B !important; }
        [data-testid="stSidebar"] .cta-flat { color: #CCCCCC !important; }
        [data-testid="stSidebar"] .cta-na   { color: #666666 !important; }
        [data-testid="stSidebar"] .cta-cat  { color: #00E5FF !important; }

        /* EKLENDI (2026-12-12, Reis talebi -- "izleme listesi KÖKBÖRÜ
           formatında olsun, çerçeveler var biraz karışık, scroll kısalsın"):
           KÖKBÖRÜ'nun watchlist CSS'i (kokboru_dashboard.py: .wl-cat/.wl-row/
           .wl-sym/.wl-price) BİREBİR Streamlit'e taşınamaz (orası düz HTML,
           burası st.button widget'ı) -- ama AYNI renkler/boyutlar/çerçevesiz
           görünüm burada da uygulanıyor: kategori başlıkları KÖKBÖRÜ'deki
           gibi turuncu+ince alt çizgi, ürün satırları çerçevesiz/şeffaf,
           dikey boşluk daraltıldı (daha kısa scroll). Sadece bu container'a
           (key="cta_watchlist") özel, sidebar'ın başka hiçbir yerini
           ETKİLEMİYOR.
        */
        .st-key-cta_watchlist .cta-cat {
            color: #ff9800 !important;
            font-size: 12px !important;
            font-weight: 700 !important;
            letter-spacing: 1px !important;
            text-transform: uppercase !important;
            margin: 10px 0 4px 0 !important;
            border-bottom: 1px solid #1a2235;
            padding-bottom: 3px;
        }
        .st-key-cta_watchlist [data-testid="stHorizontalBlock"] {
            gap: 0.3rem !important;
            align-items: center !important;
            margin-bottom: -6px !important;
        }
        .st-key-cta_watchlist button[kind="secondary"] {
            background: transparent !important;
            border: none !important;
            box-shadow: none !important;
            padding: 2px 4px !important;
            min-height: 0 !important;
            height: auto !important;
            justify-content: flex-start !important;
        }
        .st-key-cta_watchlist button[kind="secondary"]:hover {
            background: rgba(48, 213, 200, 0.10) !important;
            border: none !important;
        }
        .st-key-cta_watchlist button[kind="secondary"] p {
            font-size: 16px !important;
            font-weight: 700 !important;
            color: #30D5C8 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    # DUZELTME (2026-12-07, 3. tur: "takip listesini ust tarafa cek"): baslik
    # alani kucultuldu -- ana panelde zaten "AKTIF URUN: ES" gorundugu icin
    # buyuk tekrar baslik+caption+ikinci divider kaldirildi, liste daha
    # yukaridan basliyor.
    st.markdown('<h1 style="color:#00E5FF;margin-bottom:0;">◉ CTA ERHAN TERMİNALİ</h1>', unsafe_allow_html=True)
    st.caption("Vadeli İşlemler / CTA / Piyasa İstihbaratı")

    # TASINDI (2026-12-12, Reis talebi -- "en ustteki buyuk h1 basligini
    # kaldir, UTC/saat bandini sol tarafta CTA ERHAN TERMİNALİ basliginin
    # altina tasi, orada yer var, boylece ana icerik (PANO/X ANALIZLERI)
    # en yukaridan baslasin"): bu bant onceden ana icerik alaninin EN
    # USTUNDE (eski h1 basligin hemen altinda, bkz. asagida kaldirilan
    # "TEK BANT" bloğu) tek components.html cagrisinda basiliyordu --
    # icerik/mantik/esik (MERKEZ saglik uyarisi + UTC/Fransa/geri-sayim
    # saati + AKTIF URUN, 60sn'lik gosterge esigi) HIC DEGISMEDI, sadece
    # konumu (sidebar, dar genislige uygun DIKEY istiflenmis duzen) ve
    # aktif urun kaynagi degisti: modul-seviyesi `selected_product`
    # degiskeni bu noktada (sidebar, satir ~456'dan ONCE) HENUZ
    # tanimlanmadigi icin, AYNI veriyi tasiyan
    # st.session_state["selected_product"] dogrudan okunuyor.
    _sidebar_merkez_health_banner = merkez_health_banner_html()
    _sidebar_sel_urun = st.session_state.get("selected_product", "")
    _sidebar_aktif_urun_label = f"{_sidebar_sel_urun} — {product_names.get(_sidebar_sel_urun, '')}"

    components.html(
        f"""
        {_sidebar_merkez_health_banner}
        <div style="font-family:'Courier New',monospace; font-size:12.5px; font-weight:700; color:#00E5FF;
             background:rgba(0,229,255,0.08); border:1px solid rgba(0,229,255,0.35);
             border-radius:6px; padding:8px 10px; margin:4px 0; line-height:1.7;">
            <div>UTC: <span id="cta_erhan_utc_clock">--:--:--</span></div>
            <div>Fransa: <span id="cta_erhan_fr_clock">--:--:--</span></div>
            <div>Yenilemeye: <span id="cta_erhan_refresh_countdown">30:00</span></div>
            <div style="color:#30D5C8;">AKTİF ÜRÜN: {_sidebar_aktif_urun_label}</div>
        </div>
        <div style="font-size:10.5px;color:#777;margin:0 0 4px;line-height:1.4;">Karar Motoru skorları ayrıca her 60sn'de kendiliğinden tazelenir</div>
        <script>
        (function() {{
            // DUZELTME (2026-12-12): sayfa geneli yenileme 30 dakikada bir
            // (MERKEZ'in gercek veri senkron kadansi) -- bkz. app.py'deki
            // _PAGE_AUTOREFRESH_MS. Bu sayac sadece BILGILENDIRME amacli,
            // GERCEK yenileme st_autorefresh'ten (varsa) geliyor.
            var remaining = 30 * 60;
            var frFormatter = new Intl.DateTimeFormat('tr-TR', {{
                timeZone: 'Europe/Paris', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
            }});
            function fmt(sec) {{
                var m = String(Math.floor(sec / 60)).padStart(2, '0');
                var s = String(sec % 60).padStart(2, '0');
                return m + ':' + s;
            }}
            function tick() {{
                var now = new Date();
                var hh = String(now.getUTCHours()).padStart(2, '0');
                var mm = String(now.getUTCMinutes()).padStart(2, '0');
                var ss = String(now.getUTCSeconds()).padStart(2, '0');
                document.getElementById('cta_erhan_utc_clock').textContent = hh + ':' + mm + ':' + ss;
                document.getElementById('cta_erhan_fr_clock').textContent = frFormatter.format(now);
                remaining -= 1;
                if (remaining < 0) {{
                    remaining = 0;
                }}
                document.getElementById('cta_erhan_refresh_countdown').textContent = fmt(remaining);
            }}
            tick();
            setInterval(tick, 1000);
        }})();
        </script>
        """,
        height=200 if _sidebar_merkez_health_banner else 150,
    )

    st.divider()

    _sel = st.session_state["selected_product"]

    # DUZELTME (2026-12-12, Reis talebi -- "KÖKBÖRÜ formatında, çerçevesiz,
    # scroll daha kısa olsun"): container'a key="cta_watchlist" verildi --
    # Streamlit 1.33+'te bu, yukarida tanimlanan ".st-key-cta_watchlist" CSS
    # secicisinin TAM OLARAK bu listeye (ve BASKA HICBIR YERE) uygulanmasini
    # saglayan kararli bir class ekliyor.
    with st.container(height=620, key="cta_watchlist"):
        for _cat_name, _codes in product_categories.items():
            st.markdown(
                f'<div class="cta-cat">{_cat_name.upper()}</div>',
                unsafe_allow_html=True,
            )
            for _code in _codes:
                _pd = get_price_data(_code)
                _last = _pd.get("last")
                _chg_pct = _pd.get("change_pct")

                # DUZELTME (2026-12-08, 10. tur): inline style="color:... !important"
                # Streamlit'in sanitize edicisi tarafindan TAMAMEN siliniyordu
                # (DevTools'ta dogrulandi). Renk artik yukarida tanimlanan
                # .cta-up/.cta-down/.cta-flat/.cta-na CSS class'lari ile
                # veriliyor, font-size/font-weight inline kaliyor (onlar
                # siliniyordu). EKLENDI (2026-12-12): boyutlar KÖKBÖRÜ'nun
                # .wl-price (16px) / .wl-pct (13px) ile AYNI yapildi (eskiden
                # 17px'ti) -- daha sikisik/kisa bir satir icin.
                if _last is None:
                    _price_html = '<span class="cta-na" style="font-size:13px;">Veri Yok</span>'
                else:
                    _price_str = f"{_last:,.2f}" if abs(_last) >= 10 else f"{_last:,.4f}"
                    if _chg_pct is None:
                        _dir_class = "cta-flat"
                        _chg_html = '<span class="cta-na">—</span>'
                    else:
                        _dir_class = "cta-up" if _chg_pct > 0 else ("cta-down" if _chg_pct < 0 else "cta-flat")
                        _chg_sign = "+" if _chg_pct > 0 else ""
                        _chg_html = f'<span class="{_dir_class}" style="font-weight:700;font-size:13px;">{_chg_sign}{_chg_pct:.2f}%</span>'
                    _price_html = (
                        f'<span class="{_dir_class}" style="font-weight:700;font-size:16px;">{_price_str}</span>'
                        f'<br>{_chg_html}'
                    )

                _is_sel = _code == _sel
                _star = " ⭐" if _code in FULL_DATA_CODES else ""
                _label = f"● {_code}{_star}" if _is_sel else f"{_code}{_star}"

                _col1, _col2 = st.columns([1.3, 1])
                with _col1:
                    if st.button(
                        _label,
                        key=f"prod_btn_{_code}",
                        use_container_width=True,
                        type="secondary",
                        help=product_names.get(_code, ""),
                    ):
                        st.session_state["selected_product"] = _code
                        st.rerun()
                with _col2:
                    st.markdown(
                        f'<div style="text-align:right;line-height:1.3;padding-top:2px;">{_price_html}</div>',
                        unsafe_allow_html=True,
                    )

selected_product = st.session_state["selected_product"]

# ============================================================
# VERİLER
# ============================================================
all_tweets = load_json_files(TWEETS_DIR, "tweets_*.json")
all_analysis = load_json_files(ANALYSIS_DIR, "analysis_*.json")
# DUZELTME (2026-11-11, Reis'in "tickmill tamamen yanlis" bulgusu): ESKIDEN
# "rss_*.json" deseni data/rss/ altindaki "rss_latest.json" adli, artik
# hicbir script tarafindan uretilmeyen/yazilmayan ESKI/KALINTI bir dosyayi
# da yakaliyordu -- o dosyanin 33. kayitindan itibaren icerigi gercek
# Tickmill makalesi DEGIL, Nitter uzerinden cekilmis Ispanyolca Twitter/X
# retweet'leriydi (source: "misterpuertas"/"juanjesusmontoy"), ve bu yuzden
# TICKMILL YORUMLARI panelinde İspanyolca tweet metinleri goruluyordu.
# scripts/fetch_rss.py SADECE gercek Tickmill feed'ini (tickmill.com/blog/
# rss/feed.xml) cekiyor ve HER ZAMAN tarihli "rss_YYYYMMDD_HHMMSS.json"
# adiyla yaziyor -- bu yuzden desen artik SADECE o tarihli dosyalarla
# eslesecek sekilde sikilastirildi (rss_latest.json gibi bir kalinti bir
# daha asla yakalanmaz). Ayrica ikinci bir guvenlik katmani olarak,
# source alani "tickmill" OLMAYAN hicbir kayit (orn. yanlislikla baska
# bir pipeline'dan sizan bir X/Twitter kaydi) bu panele asla girmesin diye
# asagida ayrica filtreleniyor.
all_rss = load_json_files(RSS_DIR, "rss_2*_*.json")
all_rss = [a for a in all_rss if str(a.get("source", "")).strip().lower() == "tickmill"]
synthesis_snapshot = load_synthesis_snapshot()

x_with_assets = [a for a in all_analysis if a.get("varliklar") and len(a.get("varliklar", [])) > 0]
x_analyzed = len(x_with_assets)
x_total = len(all_analysis)
rss_total = len(all_rss)


# ============================================================
# YARDIMCI FONKSİYONLAR
# ============================================================

def soften_score(score, cap=0.75):
    try:
        s = float(score)
    except Exception:
        return 0.0
    if s > cap:
        return cap
    if s < -cap:
        return -cap
    return s


def build_segments_for(code):
    """
    DUZELTME (2026-11-12, Reis'in "rakamlar karisik, MGC CONFLICT yaziyor
    ama skor +0.570" bulgusu + "tazeligi nasil goreyim" sorusu uzerine):
    her segmente artik o kanitin kendi zaman damgasi da ekleniyor
    (X analizi icin "analyzed_at", Tickmill RSS icin "published_at") ki
    SON KANIT sutunu bundan hesaplanabilsin.
    """
    segments = []
    code_u = code.upper().strip()
    for item in all_analysis:
        username = (item.get("username") or "").strip()
        ts = item.get("analyzed_at", "")
        for v in (item.get("varliklar") or []):
            sembol = (v.get("sembol") or "").upper().strip()
            if sembol == code_u:
                segments.append((v.get("yon", "NÖTR"), "@" + username if username else "X", ts))
    for item in all_rss:
        ts = item.get("published_at", "")
        for v in (item.get("varliklar") or []):
            sembol = (v.get("sembol") or "").upper().strip()
            if sembol == code_u:
                segments.append((v.get("yon", "NÖTR"), "tickmill", ts))
    return segments


def _parse_any_dt(ts):
    """ISO (X analizleri) VEYA RFC2822 (Tickmill RSS 'published_at') tarih
    formatlarini tek bir timezone-aware datetime'a cevirir. Ayristiramazsa
    None doner (exception firlatmaz)."""
    if not ts:
        return None
    try:
        t = str(ts).replace("Z", "+00:00")
        dt = datetime.fromisoformat(t)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        pass
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(str(ts))
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def freshness_label(segments):
    """
    YENI (2026-11-12): bir urunun skoruna katki yapan kanitlarin EN YENISI
    ne kadar once geldi -- saat/gun cinsinden, renkli nokta ile birlikte.
    Reis'in "ben nasil anlayabilirim ki" sorusuna cevap: CTA RADARI
    tablosu tek basina bunu hic gostermiyordu, artik SON KANIT sutununda
    gosteriliyor.
      🟢 < 6 saat   🟡 6-24 saat   🔴 > 24 saat (gun cinsinden)
    Hic kanit/tarih yoksa "—" doner.
    """
    newest = None
    for seg in segments:
        ts = seg[2] if len(seg) > 2 else None
        dt = _parse_any_dt(ts)
        if dt and (newest is None or dt > newest):
            newest = dt
    if newest is None:
        return "⚫", "—"
    age_hours = max(0.0, (datetime.now(timezone.utc) - newest).total_seconds() / 3600.0)
    if age_hours < 6:
        dot = "🟢"
    elif age_hours < 24:
        dot = "🟡"
    else:
        dot = "🔴"
    if age_hours < 1:
        text = f"{max(1, int(round(age_hours * 60)))}dk önce"
    elif age_hours < 24:
        text = f"{int(age_hours)}s önce"
    else:
        text = f"{int(age_hours // 24)}g önce"
    return dot, text


# DUZELTME (2026-11-12, Reis'in "rakamlar karisik degil mi" bulgusu):
# ESKIDEN bu tablonun renkli DURUM etiketi (asagida kaldirilan
# compute_state_from_segments ile) skordan TAMAMEN BAGIMSIZ, kendi basina
# ham bull/bear SAYIM mantigiyla hesaplaniyordu -- tek bir eski/zit yonlu
# tweet bile yeterliydi hep "CONFLICT" damgasi vurmaya, ve bu yuzden bir
# urun (orn. MGC) ekranda "CONFLICT" gorunurken yaninda +0.570 gibi
# guclu bir skor gosterebiliyordu -- etiket ile sayi birbirini YALANLIYORDU.
# Artik DURUM, skorun KENDISINI ureten synthesis_engine.py'nin dondurdugu
# "state" alanindan okunuyor (ayni agirlik+tazelik+gercek celiski-orani
# mantigi) -- yani etiket ve sayi artik HER ZAMAN birbirini dogruluyor.
# Ayrica tum durum etiketleri artik Turkce gosteriliyor.
DURUM_TR = {
    "BULLISH": "YUKARI",
    "BEARISH": "AŞAĞI",
    "NEUTRAL": "NÖTR",
    "CONFLICT": "ÇELİŞKİLİ",
    "INSUFFICIENT": "YETERSİZ",
}


def state_color(state, score=0.0):
    if state == "BULLISH":
        return "#00E676"
    if state == "BEARISH":
        return "#FF3B3B"
    if state == "CONFLICT":
        return "#FF8C00"
    if state == "NEUTRAL":
        return "#FFC107"
    return "#333333"


# DUZELTME (2026-11-12, Reis'in "rakamlar hic bir anlam ifade etmiyor"
# bulgusu): Ham ondalikli skor (+0.467, -0.174 gibi) okuyucuya hicbir sey
# anlatmiyordu. Onun yerine yon + siddet gosteren bir ok rozeti kullaniyoruz:
# YUKARI -> yesil yukari ok (siddetliyse cift ok), AŞAĞI -> kirmizi asagi ok
# (siddetliyse cift ok), NÖTR -> sari yatay ok, ÇELİŞKİLİ/YETERSİZ -> ok yok
# (yon zaten belirsiz/yok). Esik degeri synthesis_engine.py'nin kendi
# SCORE_THRESHOLD=0.35 siniflandirmasiyla uyumlu olacak sekilde secildi:
# |skor| >= 0.65 -> "cok guclu" (cift ok), aksi halde tek ok.
ARROW_STRONG_THRESHOLD = 0.65


def arrow_for(state, score):
    abs_score = abs(score)
    if state == "BULLISH":
        return "▲▲" if abs_score >= ARROW_STRONG_THRESHOLD else "▲"
    if state == "BEARISH":
        return "▼▼" if abs_score >= ARROW_STRONG_THRESHOLD else "▼"
    if state == "NEUTRAL":
        return "➡"
    return ""


def offlist_products():
    offlist = {}
    for item in all_analysis:
        username = (item.get("username") or "").strip()
        for v in (item.get("varliklar") or []):
            sembol = (v.get("sembol") or "").upper().strip()
            if sembol and sembol not in TRACKED_CODES:
                e = offlist.setdefault(sembol, {"isim": v.get("isim", ""), "kaynaklar": set(), "yonler": set()})
                if username:
                    e["kaynaklar"].add("@" + username)
                e["yonler"].add(str(v.get("yon", "?")))
    for item in all_rss:
        for v in (item.get("varliklar") or []):
            sembol = (v.get("sembol") or "").upper().strip()
            if sembol and sembol not in TRACKED_CODES:
                e = offlist.setdefault(sembol, {"isim": v.get("isim", ""), "kaynaklar": set(), "yonler": set()})
                e["kaynaklar"].add("tickmill")
                e["yonler"].add(str(v.get("yon", "?")))
    return offlist


def categorize_offlist(code):
    c = code.upper().strip()
    abd_endeks = {"SPX500", "NAS100", "DXY", "VIX", "US10Y", "GER40", "UK100", "JP225"}
    if c in abd_endeks:
        return "ABD_ENDEKS"
    abd_etf = {"TLT", "SPY", "QQQ", "KWEB", "FXI", "EWJ", "EWT", "EWY", "KSTR", "HSI", "HSTECH", "HSCEI"}
    if c in abd_etf:
        return "ABD_ETF"
    emtia = {"XAUUSD", "XAGUSD", "UKOIL", "USOUSD", "BTCUSD", "SOL",
             "EURUSD", "GBPUSD", "NZDUSD", "USDJPY", "USDCAD", "USDCHF", "AUDUSD"}
    if c in emtia:
        return "EMTIA"
    us_stocks = {"AAPL", "AMD", "AMZN", "AVGO", "GOOGL", "META", "MSFT", "NVDA", "TSLA", "BABA"}
    if c in us_stocks:
        return "ABD_HISSE"
    return "ASYA"


# ============================================================
# BAŞLIK
# ============================================================
# DEGISTIRILDI (2026-12-12, Reis'in "ana 3 bolum (CTA RADARI/TICKMILL
# YORUMLARI/KARAR MOTORU) sayfanin ortasindan basliyor, cok yer
# kapliyor" talebi): Terminal basligi EN USTE alindi. Eskiden ayri ayri
# (kendi marjinleriyle) art arda basilan 4 element -- (1) MERKEZ saglik
# uyarisi, (2) UTC/Fransa/geri-sayim saat bandi, (3) bu h1 basligi,
# (4) AKTIF URUN kutusu -- simdi: basligin KENDISI en basta, hemen
# altinda ise geri kalan UCU (uyari + saat + aktif urun) TEK bir
# components.html bandinda birlestirilmis halde (asagida). Icerik,
# esik, veri KAYNAGI/mantigi DEGISMEDI -- sadece sira ve gorsel
# yogunluk (dikey yer kaplama) degisti.
# KALDIRILDI (2026-12-12, Reis talebi -- "en ustteki CTA ERHAN TERMİNALİ
# yazisini kaldir, sayfa en yukaridan baslasin"): bu h1 baslik VE altindaki
# MERKEZ sağlik uyarisi + UTC/Fransa/geri-sayim saati + AKTIF URUN bandi
# (asagida "TEK BANT" olarak anilan, components.html cagrisi) artik
# BURADA DEGIL -- ayni icerik/mantik/esik degismeden sol sidebar'a,
# "CTA ERHAN TERMİNALİ" basliginin hemen altina tasindi (bkz. yukarida
# `with st.sidebar:` bloğu). Boylece PANO/X ANALIZLERI sekmesi dogrudan
# sayfanin en ustunden basliyor.

# EKLENEN (2026-11-25, Reis'in talebi -- "arayuz benim icin en onemli
# kisim" uyarisi uzerine): bu Streamlit sayfasinin HIC otomatik yenileme
# mekanizmasi YOKTU -- sekme acik kalirsa veri (ve yukaridaki MERKEZ
# banner'i) SESSIZCE eskiyebiliyordu. KURSAD/ALPAGUT/HAZNEDAR'daki
# <meta http-equiv="refresh"> ile AYNI amac. Esik diger terminallerle
# AYNI araliktan (60sn) -- YENI bir deger icat edilmedi.
#
# DUZELTME (2026-11-27, Reis'in raporu -- "sayfayi yenileyene kadar
# temsili/bayat bir rakam gosteriyor, banner oyle kalip duruyor"): KOK
# SEBEP bulundu -- yukaridaki script st.markdown(unsafe_allow_html=True)
# ILE enjekte ediliyordu. Streamlit bu HTML'i tarayicida (React'in
# dangerouslySetInnerHTML'i ile, yani innerHTML-benzeri bir yontemle) DOM'a
# yaziyor -- ve bu, HTML5 spesifikasyonunun KENDI kurali geregi, bu sekilde
# eklenen <script> etiketlerini ASLA CALISTIRMAZ (guvenlik amacli degil,
# tarayicinin innerHTML parse davranisinin dogrudan sonucu -- script
# elementinin "calistir" bayragi hic set edilmiyor). Yani bu sayfada
# otomatik yenileme OZELLIGI GUNDEN BERI HIC CALISMAMISTI -- banner (ve
# tum sayfa) sadece KULLANICI MANUEL olarak sekmeyi yenileyince/elle bir
# etkilesimde bulununca guncelleniyordu, bu da "5684 saniye bayat" gibi
# saatlerce donmus rakamlarin ekranda kalmasini acikliyor.
#
# KALICI COZUM: ayni dosyada baska yerlerde (satir ~566/678/934) zaten
# kullanilan components.html() -- bu, HTML'i bir <iframe srcdoc="..."> icine
# yaziyor; iframe'in kendi belgesi TAM bir HTML parse/write ile olusuyor
# (innerHTML DEGIL), bu yuzden icindeki <script> normal sekilde calisir.
# YENI bir mekanizma/esik ICAT EDILMEDI -- sadece dogru (zaten projede
# mevcut) render yontemine gecildi.
#
# EKLENEN (2026-11-27, Reis'in talebi -- "yenilenmeyi fark edemedim,
# gorunur bir UTC saat ve bir de geri sayim ekle"): yukaridaki duzeltmenin
# GERCEKTEN calistigini GOZLE DOGRULANABILIR hale getirmek icin, gizli
# (height=0) setTimeout yerine GORUNUR, her saniye tikleyen gostergeler
# eklendi. Esik degismedi (hala 60sn) -- YENI bir sure ICAT EDILMEDI,
# sadece ayni 60sn'lik sureyi artik GOZLE TAKIP EDILEBILIR hale getirdik.
# Sayac 0'a ininceinde ayni window.parent.location.reload() cagrilir --
# sayfa gercekten yenilenince bu widget'in kendisi de sifirlanip yeniden
# baslar, bu da "yenilenme gercekten oldu mu" sorusuna gozle gorulur bir
# kanit saglar.
#
# BUYUTME + FRANSA SAATI (2026-11-27, Reis'in ikinci talebi -- "saati
# buyut, UTC+1 Fransa saatini de ekle"): font 13px->20px'e buyutuldu.
# Fransa saati icin SABIT "+1" eklemek YANLIS olurdu -- Fransa yaz
# saatinde (CEST) UTC+2, kis saatinde (CET) UTC+1 kullanir, DST gecisleri
# yilda iki kez degisir. Bunun yerine tarayicinin KENDI, dogru DST
# kurallarini bilen Intl.DateTimeFormat(timeZone: 'Europe/Paris') API'si
# kullanildi -- hicbir offset ICAT EDILMEDI/sabitlenmedi, DST'yi otomatik
# ve dogru hesaplayan tarayici standardina birakildi.
#
# DUZELTME (2026-11-27, Reis'in "yenilenirken sayfa beyaz cakiyor, flas
# gibi, rahatsiz edici, digerleri gibi olsun" talebi -- KOK SEBEP): asagidaki
# JS, 60sn sonra dogrudan window.parent.location.reload() CAGIRIYORDU --
# bu, tarayicinin GERCEK/TAM sayfa navigasyonu demek (beyaz flas budur).
# Gercek yenileme artik yukarida eklenen st_autorefresh (Streamlit'in kendi
# script-rerun'u) tarafindan, AYNI 60sn'de tetikleniyor -- o rerun olunca bu
# components.html widget'i da (sayfanin geri kalaniyla BIRLIKTE, flassiz)
# yeniden olusturulup sayaci kendiliginden 60'a sifirliyor. Bu yuzden JS
# tarafinda ARTIK reload() cagrilmiyor -- sadece 0'da sabitleniyor (bir
# sonraki GERCEK rerun zaten sifirlayacak). st_autorefresh paketi YOKSA (eski
# ortam), eskisi gibi reload() CAGRILMAYA DEVAM EDER -- flas doner ama
# yenileme OZELLIGI hicbir ortamda bozulmaz.
# EKLENEN (2026-12-08, Reis'in "yenilemede KARAR MOTORU kismi bir kac
# saniyeligine silikleşiyor, COT dahil degil, bu olmasin" talebi):
# calculate_signal() her cagrildiginda created_at'i O ANKI saate yaziyor --
# altindaki COT/Radar/Tickmill/Trend skorlari DEGISMESE BILE, bu tek saat
# damgasi her 60sn'lik otomatik yenilemede degistigi icin Streamlit bu
# blogu "degisti" sanip yeniden ciziyor (COT RAPORU boyle bir canli saat
# icermedigi icin etkilenmiyor). Asil veri zaten 30dk'da bir (sync) ve
# haftada bir (COT) yenilendigi icin, buradaki 5 dakikalik onbellek YENI
# bir esik/karar DEGIL -- mevcut CTA_ERHAN_SYNC_INTERVAL_MIN=30 kadansindan
# acikca daha kisa, veri asla bu kadar gecikmeyle gosterilmeyecek, sadece
# ayni veri icin her 60sn'de bir gereksiz "silikles-yeniden ciz" onleniyor.
@st.cache_data(ttl=300, show_spinner=False)
def _cached_calculate_signal(product: str):
    from core.signal_engine import calculate_signal as _calc
    return _calc(product)


# DUZELTME (2026-12-12, Reis talebi -- "yenilenirken KARAR MOTORU bir kac
# saniye silikleşiyor, daha once de denedik ama calismiyordu, bu sefer
# panel degil sadece rakamlar yenilensin"): kok neden, bu TAM SAYFA
# st_autorefresh'in her 60sn'de bir TUM script'i yeniden calistirmasiydi --
# Streamlit HER tam-script rerun'da butun sayfayi (fragment icinde olsa
# bile) kisa sureligine "calisiyor" gorunumunde soldurur; KARAR MOTORU'nun
# kendi ayri st.fragment(run_every=...)'u OLSA BILE, disaridaki bu tam
# sayfa rerun'u onu da birlikte soldurmaya devam ederdi. Cozum: bu sayfa
# genelindeki otomatik yenilemeyi, MERKEZ'in GERCEK veri senkron kadansina
# (asagidaki "CTA_ERHAN_SYNC_INTERVAL_MIN=30" notunda zaten adi gecen,
# var olan 30 dakikalik kadans -- YENI bir sure UYDURULMADI) indirdik;
# KARAR MOTORU'nun KENDI skorlari ise artik asagida ayri bir
# st.fragment(run_every=60) icinde, bu tam-sayfa rerun'undan BAGIMSIZ
# olarak 60sn'de bir kendi kendine (sayfanin geri kalanini sondurmadan)
# yenileniyor.
_PAGE_AUTOREFRESH_MS = 30 * 60_000  # 30 dakika (CTA_ERHAN_SYNC_INTERVAL_MIN=30 ile ayni kadans)

if HAS_AUTOREFRESH:
    st_autorefresh(interval=_PAGE_AUTOREFRESH_MS, key="cta_erhan_full_page_autorefresh")
else:
    # Paket yoksa: eski (flasli ama calisan) tam-sayfa reload'a, GORUNMEZ
    # (height=0) ayri bir widget'ta geri dusuyoruz -- asagidaki GORUNUR saat
    # widget'i artik reload() CAGIRMIYOR (iki ayri yenileme mekanizmasinin
    # CAKISMASINI onlemek icin), sadece sayaci gosteriyor.
    components.html(
        f"<script>setTimeout(function(){{ window.parent.location.reload(); }}, {_PAGE_AUTOREFRESH_MS});</script>",
        height=0,
    )

# NOT (2026-12-12): eski "TEK BANT" (MERKEZ sağlik uyarisi + UTC/Fransa/
# geri-sayim saati + AKTIF URUN) burada DEGIL artik -- sol sidebar'a
# tasindi (bkz. `with st.sidebar:` blogundaki components.html cagrisi).
# `selected_product`/`product_names` bu noktada zaten tanimli oldugu icin
# ileride ayni veriye ana icerikte ihtiyac duyulursa buradan okunabilir.


def make_bar_html(yon, skor):
    yon_str = str(yon).upper().strip()
    try:
        skor_val = float(skor)
    except Exception:
        skor_val = 0.0

    if "YUKARI" in yon_str or "BULL" in yon_str:
        color = "#00E676"; emoji = "🟢"
        score = abs(skor_val) if skor_val != 0 else 0.5
    elif "AŞAĞI" in yon_str or "BEAR" in yon_str:
        color = "#FF3B3B"; emoji = "🔴"
        score = -abs(skor_val) if skor_val != 0 else -0.5
    else:
        color = "#FFC107"; emoji = "🟡"
        score = 0.0

    pct = min(100, abs(score) * 100)
    return f'''<div style="display:flex;align-items:center;gap:8px;margin:4px 0;">
        <span style="font-size:13px;font-weight:700;color:#FFF;min-width:70px;">{emoji} {yon}</span>
        <div style="flex:1;background:#1a1a1a;height:14px;border-radius:3px;overflow:hidden;border:1px solid #1E4FA8;">
            <div style="width:{pct:.0f}%;height:100%;background:{color};"></div>
        </div>
        <span style="color:{color};font-weight:800;font-size:13px;min-width:45px;text-align:right;">{score:+.2f}</span>
    </div>'''


# ============================================================
# SEKMELER
# ============================================================
tab_pano, tab_x = st.tabs(["📊 PANO", f"📱 X ANALİZLERİ ({x_analyzed} / {x_total})"])


# ============================================================
# SEKME 1 — PANO
# ============================================================
with tab_pano:
    # DUZELTME (2026-12-08, Reis talebi -- "eski haline getir, uc esit
    # parca"): kolon genislikleriyle ugrasmak yerine Kategori Detaylari
    # tablosu TRANSPOZE edildi (kategoriler ust sutun, metrikler satir) --
    # bu yuzden genislik ihtiyaci kalmadi, orijinal esit-uctebir duzene
    # donuluyor.
    col_left, col_mid, col_right = st.columns(3)

    # ---------- SOL: CTA RADARI ----------
    with col_left:
        st.markdown("### 🔴 CTA RADARI")

        if synthesis_snapshot:
            results = synthesis_snapshot.get("results", {})

            if results:
                STATE_ICONS = {
                    "BULLISH": "🟢", "BEARISH": "🔴", "NEUTRAL": "⚪",
                    "CONFLICT": "🟠", "INSUFFICIENT": "⚫",
                }

                html_rows = ""
                for code, r in sorted(results.items()):
                    if code.upper() not in TRACKED_CODES:
                        continue

                    raw_score = r.get("score", 0.0)
                    score = soften_score(raw_score, cap=0.75)
                    segments = build_segments_for(code)
                    # DUZELTME (2026-11-12): DURUM artik segmentlerden ayri/ham
                    # bir sayimla DEGIL, skorun kendisini ureten synthesis
                    # engine'in "state" alanindan okunuyor -- bkz. yukarida
                    # DURUM_TR tanimindaki aciklama.
                    state = r.get("state", "INSUFFICIENT")
                    emoji = STATE_ICONS.get(state, "⚫")
                    durum_tr = DURUM_TR.get(state, state)

                    kaynak_set = []
                    seen_k = set()
                    for seg in segments:
                        kaynak = seg[1]
                        if kaynak not in seen_k:
                            seen_k.add(kaynak)
                            kaynak_set.append(kaynak)
                    kanit = len(kaynak_set)
                    kaynak_str = _html.escape(", ".join(kaynak_set)) if kaynak_set else "—"

                    fresh_dot, fresh_text = freshness_label(segments)

                    color = state_color(state, score)
                    pct = min(100, abs(score) * 100) if state != "INSUFFICIENT" else 0

                    if state == "INSUFFICIENT":
                        durum_html = (
                            '<div style="display:flex;align-items:center;gap:10px;">'
                            f'<span style="font-size:14px;color:#666;min-width:110px;">{emoji} —</span>'
                            '<div style="flex:1;background:#0a0a0a;height:16px;border-radius:3px;'
                            'border:1px solid #333;"></div>'
                            '<span style="color:#666;font-weight:800;font-size:13px;min-width:60px;text-align:right;">—</span>'
                            '</div>'
                        )
                    else:
                        arrow = arrow_for(state, score)
                        if state == "BULLISH":
                            arrow_color = "#00E676"
                        elif state == "BEARISH":
                            arrow_color = "#FF3B3B"
                        elif state == "NEUTRAL":
                            arrow_color = "#FFC107"
                        else:
                            arrow_color = "#888"
                        durum_html = (
                            '<div style="display:flex;align-items:center;gap:10px;">'
                            f'<span style="font-size:14px;font-weight:700;color:#FFF;min-width:110px;">{emoji} {durum_tr}</span>'
                            f'<div style="flex:1;background:#1a1a1a;height:16px;border-radius:3px;overflow:hidden;border:1px solid #1E4FA8;">'
                            f'<div style="width:{pct:.0f}%;height:100%;background:{color};"></div>'
                            '</div>'
                            f'<span style="color:{arrow_color};font-weight:800;font-size:16px;min-width:30px;text-align:right;">{arrow}</span>'
                            '</div>'
                        )

                    html_rows += f"""
                    <tr>
                        <td style="color:#00E5FF;font-size:16px;font-weight:800;padding:6px 8px;border-bottom:1px solid #1E4FA8;width:52px;">{code}</td>
                        <td style="padding:6px 8px;border-bottom:1px solid #1E4FA8;">{durum_html}</td>
                        <td style="color:#FFF;font-size:14px;font-weight:800;padding:6px 4px;border-bottom:1px solid #1E4FA8;text-align:center;width:45px;">{kanit}</td>
                        <td style="color:#B8D4FF;font-size:12px;font-weight:600;padding:6px 6px;border-bottom:1px solid #1E4FA8;width:130px;word-break:break-word;">{kaynak_str}</td>
                        <td style="color:#DDD;font-size:12px;font-weight:700;padding:6px 6px;border-bottom:1px solid #1E4FA8;width:90px;white-space:nowrap;text-align:center;">{fresh_dot} {fresh_text}</td>
                    </tr>
                    """

                html_table = f"""
                <div style="overflow-x:auto;">
                <table style="width:100%;border-collapse:collapse;background:#0a0a0a;border:1px solid #1E4FA8;border-radius:6px;">
                    <thead>
                        <tr style="background:#0F2A5C;">
                            <th style="color:#FFF;font-size:14px;font-weight:800;padding:8px 8px;text-align:left;border-bottom:2px solid #00E5FF;">KOD</th>
                            <th style="color:#FFF;font-size:14px;font-weight:800;padding:8px 8px;text-align:left;border-bottom:2px solid #00E5FF;">DURUM</th>
                            <th style="color:#FFF;font-size:14px;font-weight:800;padding:8px 4px;text-align:center;border-bottom:2px solid #00E5FF;">KANIT</th>
                            <th style="color:#FFF;font-size:14px;font-weight:800;padding:8px 6px;text-align:left;border-bottom:2px solid #00E5FF;">KAYNAK</th>
                            <th style="color:#FFF;font-size:14px;font-weight:800;padding:8px 6px;text-align:center;border-bottom:2px solid #00E5FF;">SON KANIT</th>
                        </tr>
                    </thead>
                    <tbody>
                        {html_rows}
                    </tbody>
                </table>
                </div>
                """
                tracked_count = sum(1 for c in results if c.upper() in TRACKED_CODES)
                iframe_height = 50 + tracked_count * 44
                components.html(html_table, height=iframe_height, scrolling=False)

                gen = __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                st.caption(f"Snapshot: {gen} | Skor üst sınırı: ±0.75")
        else:
            st.info("Snapshot bulunamadı.")

        # --- WAYNE ENTERPRISE EL KİTABI UYARILARI (BURAYA EKLENDİ) ---
        st.markdown("---")
        st.markdown("### 🎯 WAYNE PROTOKOLÜ")
        
        try:
            with open("data/latest_wayne_analysis.json", "r", encoding="utf-8") as f:
                wayne_data = json.load(f)
                
            for asset in wayne_data.get("data", []):
                ticker = asset["ticker"]
                asset_name = asset["asset_name"]
                direction = asset["direction"]
                tags = asset.get("status_tags", [])
                
                if direction == "BULLISH": color = "#00E676"
                elif direction == "BEARISH": color = "#FF3B3B"
                elif direction == "NEUTRAL": color = "#FFC107"
                else: color = "#999999"
                
                st.markdown(f"**{ticker}** ({asset_name}) | Yön: <span style='color:{color};font-weight:bold;'>{direction}</span>", unsafe_allow_html=True)
                
                for tag in tags:
                    if "DİP" in tag: st.success(tag)
                    elif "STOP" in tag: st.warning(tag)
                    elif "AŞIRI" in tag: st.info(tag)
                    else: st.error(tag)
        except FileNotFoundError:
            st.caption("Henüz işlenmiş bir Wayne tablosu yok.")
        # -----------------------------------------------------------

    # ---------- ORTA: TICKMILL ----------
    with col_mid:
        st.markdown("### 📰 TICKMILL YORUMLARI")
        st.caption(f"Toplam: {rss_total} makale")

        if not all_rss:
            st.caption("Henüz RSS makalesi yok.")
        else:
            rss_html = ""
            # DUZELTME (2026-10-27, "components.v1.html" cokme hatasi sonrasi):
            # RSS/Tickmill'den gelen basliklar, yorumlar ve icerik metinleri
            # HTML-ESCAPE EDILMEDEN dogrudan f-string ile HTML'e gomuluyordu.
            # Haber metninde "<", ">", '"' gibi karakterler gecerse (ozellikle
            # linkli/alintili makalelerde cok olasi) uretilen HTML bozuluyor,
            # tarayici bunu "h<\div><div style=" gibi anlamsiz bir statik
            # dosya yoluna cevirip OSError/ASGI exception'i tetikliyordu. Tum
            # disaridan gelen metin alanlari simdi _html.escape() ile temizleniyor.
            for article in all_rss[-15:][::-1]:
                title_tr = _html.escape(article.get("title_tr", "").strip())
                title_en = _html.escape(article.get("title_en", "").strip())
                display_title = title_tr or title_en
                content_tr = _html.escape(article.get("content_tr", "").strip())
                content_en = _html.escape(article.get("content_en", "").strip())
                yorum = _html.escape(article.get("yorum", "").strip())
                varliklar = article.get("varliklar", [])
                published = _html.escape(str(article.get("published_at", "")))

                varlik_html = ""
                for v in varliklar:
                    sembol = _html.escape(str(v.get("sembol", "?")))
                    isim = _html.escape(str(v.get("isim", "")))
                    vyon = v.get("yon", "NÖTR")
                    skor = v.get("skor", 0.5)
                    gerekce = _html.escape(str(v.get("gerekce", "")))
                    bar = make_bar_html(vyon, skor)
                    varlik_html += (
                        f'<div style="background:#0a0a0a;border:1px solid #1E4FA8;border-radius:4px;padding:8px 12px;margin:6px 0;">'
                        f'<div style="color:#FFFFFF;font-size:16px;font-weight:800;margin-bottom:4px;">{sembol} — {isim}</div>'
                        f'{bar}'
                        f'<div style="color:#DDDDDD;font-size:14px;margin-top:4px;line-height:1.5;">{gerekce}</div>'
                        f'</div>'
                    )

                yorum_html = ""
                if yorum:
                    yorum_html = (
                        f'<div style="background:#0F2A5C;padding:10px 14px;border-radius:6px;margin:8px 0;border-left:4px solid #00E5FF;">'
                        f'<div style="color:#FFFFFF;font-size:14px;font-weight:800;margin-bottom:5px;">💬 YORUM</div>'
                        f'<div style="color:#FFFFFF;font-size:15px;font-weight:700;line-height:1.6;">{yorum}</div>'
                        f'</div>'
                    )

                original_html = ""
                if content_en:
                    original_html += f'<div style="color:#FFFFFF;font-size:14px;font-weight:800;margin:8px 0 4px;">🇬🇧 İngilizce:</div><div style="color:#DDDDDD;font-size:14px;line-height:1.6;">{content_en[:1500]}</div>'
                if content_tr:
                    original_html += f'<div style="color:#FFFFFF;font-size:14px;font-weight:800;margin:8px 0 4px;">🇹🇷 Türkçe:</div><div style="color:#DDDDDD;font-size:14px;line-height:1.6;">{content_tr[:1500]}</div>'

                rss_html += f'''
                <details style="margin:6px 0;border:1px solid #1E4FA8;border-radius:6px;background:#0a0a0a;">
                    <summary style="color:#FFFFFF;font-size:16px;font-weight:700;padding:10px 12px;cursor:pointer;list-style:none;">
                        📝 {display_title[:70]}
                    </summary>
                    <div style="padding:10px 12px;">
                        {yorum_html}
                        {varlik_html}
                        <details style="margin:8px 0;border:1px solid #333;border-radius:4px;background:#050505;">
                            <summary style="color:#FFFFFF;font-size:15px;font-weight:700;padding:8px 10px;cursor:pointer;list-style:none;">📄 Orijinal + Çeviri</summary>
                            <div style="padding:8px 10px;">{original_html}</div>
                        </details>
                        <div style="color:#999;font-size:12px;margin-top:6px;">🕐 {published}</div>
                    </div>
                </details>
                '''

            components.html(rss_html, height=700, scrolling=True)

    # ---------- SAĞ: KARAR MOTORU + COT RAPORU ----------
    with col_right:
        # DUZELTME (2026-12-08, 14. tur, Reis talebi): basligin geri kalani
        # turkuaz kalsin, ama secili urun kodu (ES vb.) beyaz olsun --
        # ayirt edilmesi kolaylassin diye.
        st.markdown(
            f'<h3>🎯 KARAR MOTORU: <span class="cta-code-white">{selected_product}</span></h3>',
            unsafe_allow_html=True,
        )

        # DUZELTME (2026-12-12, Reis talebi -- "yenilenirken panel degil
        # sadece rakamlar yenilensin, daha once denedik olmadi"): bu blok
        # artik ayri bir st.fragment -- Streamlit'in kendi fragment
        # mekanizmasi, SADECE bu fonksiyon yeniden calistiginda (60sn'de
        # bir, run_every=60) sayfanin GERI KALANINI soldurmuyor/yeniden
        # cizmiyor (eskiden TUM sayfa st_autorefresh ile 60sn'de bir
        # yeniden calisiyordu, bu da Streamlit'in standart "calisiyor"
        # soluklugunu TUM sayfaya -- en cok da buradaki renkli kutulara --
        # uyguluyordu). Asagidaki _sig/_extremity, COT RAPORU'nun en
        # altindaki ayri bir blokta (bkz. "_cta_karar_ctx") TEKRAR
        # kullanilacagi icin session_state'e yaziliyor -- fragment'in KENDI
        # yerel degiskenleri disaridan GORULEMEZ, bu yuzden YENI bir tasima
        # yontemi (session_state) GEREKTI, hesaplamanin kendisi DEGISMEDI.
        @st.fragment(run_every=60)
        def _render_karar_motoru(_product: str):
            try:
                from core.signal_engine import MAJOR_PRODUCTS
                _sig = _cached_calculate_signal(_product)

                # LOG
                try:
                    from core.signals_db import global_signals_db as _gdb
                    from datetime import datetime as _dt, timezone as _tz
                    _today = _dt.now(_tz.utc).strftime("%Y-%m-%d")
                    _ex = _gdb.get_active_signal(_product)
                    _log_it = True
                    if _ex:
                        if ((_ex.get("created_at") or "")[:10] == _today and
                            _ex.get("signal") == _sig.get("signal")):
                            _log_it = False
                    if _log_it:
                        _sig["signal_id"] = _gdb.log_signal(_sig)
                except Exception:
                    pass

                _conf = _sig.get("confidence", 0)
                _signal = _sig.get("signal", "BEKLE")
                _cot_s = _sig.get("cot_score", 0)
                _radar_s = _sig.get("radar_score", 0)
                _tm_s = _sig.get("tickmill_score", 0)
                _trend_s = _sig.get("trend_score", 0)
                _trend_fresh = _sig.get("trend_freshness", "UNAVAILABLE")
                _trend_persist = _sig.get("trend_persistence", 0)
                _signal_type = _sig.get("signal_type", "mixed")
                _validity = _sig.get("validity_reason", "mixed")
                _created = _sig.get("created_at", "")
                # MADDE23_PARTIAL_BADGE_V1: calculate_signal()'in dondurdugu
                # status_tags listesi (STALE_COT / PARTIAL:<alan>) burada
                # gorsellestiriliyor. YENI bir hesap YOK, sadece gosterim.
                _status_tags = _sig.get("status_tags", [])
                _tag_badges = []
                for _t in _status_tags:
                    if _t.startswith("PARTIAL:"):
                        _tag_badges.append(f"[PARTIAL: {_t.split(':', 1)[1]}]")
                    else:
                        _tag_badges.append(f"[{_t}]")
                # P2_PROXY_BADGE_V1 (Reis onayli, ek-sadece gosterim): calculate_signal()'in
                # donup P0_MIKRO_PROXY_PARENT_V1 ile eklenen cot_parent_symbol/cot_proxy_source
                # alanlarini KULLANICIYA GORUNUR kilan rozet -- mikro kontrat kendi COT
                # kaydi olmadigi icin ana kontratin GERCEK verisini (ayni kilitlerle) odunc
                # aldiginda ekranda acikca "[COT PROXY: ES]" seklinde gosterilir. YENI bir
                # hesap/skor YOK, sadece zaten var olan alanin gorsellestirilmesi.
                _proxy_parent = _sig.get("cot_parent_symbol")
                if _sig.get("cot_proxy_source") == "PROXY_PARENT" and _proxy_parent:
                    _tag_badges.append(f"[COT PROXY: {_proxy_parent}]")

                # FAZ_2_DATA_HEALTH_OVERRIDE_DISPLAY_V1 (Reis onayi --
                # 2026-12-30): calculate_signal()'in ZATEN urettigi
                # status_tags'tan core.signal_engine.derive_data_health/
                # derive_override_applied ile SAF, salt-okunur bir ozet
                # turetilip rozet satirina eklenir. YENI bir hesap/esik
                # YOK, skor/sinyale HICBIR SEKILDE geri yazilmaz. NOT:
                # locked_penalty_applied (rapor-ozel KILITLI/-15p cezasi)
                # BILEREK burada YOK -- 2026-12-22 tarihli Reis karari
                # (P2_4_KILIT_YILDIZ_BASKILAMA_A2_V1) geregi bu alan
                # SADECE haftalik rapora (email/Telegram) ozel kalir,
                # terminale (burasi) sizmaz; bu izolasyon 2026-12-30'da
                # yeniden onaylanip DEGISTIRILMEDI.
                try:
                    from core.signal_engine import derive_data_health, derive_override_applied
                    _data_health = derive_data_health(_status_tags)
                    _override_applied = derive_override_applied(_status_tags)
                    if _data_health != "OK":
                        _tag_badges.append(f"[DATA_HEALTH: {_data_health}]")
                    if _override_applied:
                        _tag_badges.append(f"[OVERRIDE_APPLIED: {', '.join(_override_applied)}]")
                except Exception as _dh_exc:
                    # DUZELTME (2026-12-30, Reis talebi -- "sessiz yutma
                    # bitsin, UI kirilmasin"): daha once burada "except
                    # Exception: pass" vardi -- bu, derive_data_health/
                    # derive_override_applied icinde (veya import'ta) bir
                    # hata olsa dahi EKRANDA/LOGDA HICBIR IZ birakmiyordu,
                    # kor nokta yaratiyordu. Artik ana BEKLE/AL/SAT karti
                    # ETKILENMEDEN (bu blok hala ayri try/except icinde,
                    # disaridaki render'i KIRMAZ) kucuk, gorunur bir uyari
                    # basiliyor -- YENI bir hesap/skor YOK, sadece sessiz
                    # yutmanin yerine gorunurluk eklendi.
                    st.caption(f"⚠️ DATA_HEALTH/OVERRIDE_APPLIED türetilemedi: {_dh_exc}")
                _badge_line = (
                    f'<div style="font-size:11px;color:#FFB300;margin-top:4px;">{" ".join(_tag_badges)}</div>'
                    if _tag_badges else ""
                )

                if "GÜÇLÜ AL" in _signal or _signal == "AL":
                    _color = "#00E676"
                elif "GÜÇLÜ SAT" in _signal or _signal == "SAT":
                    _color = "#FF3B3B"
                else:
                    _color = "#999"

                st.markdown(f"""
                <div style="background:#0a0a0a;border:2px solid {_color};border-radius:6px;padding:12px;margin-bottom:8px;">
                    <div style="font-size:24px;font-weight:900;color:{_color};margin-bottom:8px;">
                        {_signal}  <span style="font-size:16px;color:#FFF;">|</span>  <span style="font-size:16px;color:#00E5FF;">Güven %{_conf:.1f}</span>
                    </div>
                    <div style="font-size:11px;color:#AAA;">
                        {_created[:19].replace('T', ' ')} UTC | {_signal_type} sinyal | Validity: {_validity}
                    </div>
                    {_badge_line}
                </div>
                """, unsafe_allow_html=True)

                col_s1, col_s2, col_s3, col_s4 = st.columns(4)
                with col_s1:
                    st.metric("COT", f"{_cot_s:+.3f}")
                    try:
                        from core.signal_engine import get_cot_extremity_info
                        _extremity = get_cot_extremity_info(_product)
                    except Exception:
                        _extremity = {"extremity_level": None, "weeks_available": 0, "status": "YETERSIZ"}
                with col_s2:
                    st.metric("Radar", f"{_radar_s:+.3f}")
                with col_s3:
                    st.metric("Tickmill", f"{_tm_s:+.3f}")
                with col_s4:
                    if _trend_fresh == "OK":
                        st.metric("Trend (EWMAC)", f"{_trend_s:+.3f}", help=f"Süreklilik: {_trend_persist} periyot")
                    else:
                        st.metric("Trend (EWMAC)", "veri yok")

                # DUZELTME (2026-12-08, 18. tur) + (2026-12-12 tasima): bu
                # uyari/bilgi metinleri COT RAPORU'nun en altinda AYRI bir
                # blokta (fragment DISINDA, cunku COT RAPORU'nun kendisi
                # 60sn'de bir degil SADECE kullanici urun degistirdiginde
                # yeniden cizilmeli) gosteriliyor -- bu yuzden _sig/_extremity
                # burada session_state'e yaziliyor, hesap/ICERIK DEGISMEDI.
                st.session_state["_cta_karar_ctx"] = {"product": _product, "sig": _sig, "extremity": _extremity}
            except Exception as _e:
                st.session_state["_cta_karar_ctx"] = {}
                st.caption(f"⚠️ Karar motoru hatası: {_e}")

        _render_karar_motoru(selected_product)

        st.divider()

        # FAZ 6 (2026-12-22): tek, sade COT Unwind (Pozisyon Cozulmesi) ozet
        # karti -- cot_unwind/cot_unwind_ui_card.py'den bare-name import ile
        # cagrilir (cot_unwind/ bir Python paketi DEGIL, Faz 5'teki ayni
        # sys.path deseni kullanilir). Salt-okunur: gercek kilitli
        # config/unwind_thresholds.json'u SADECE okur, hicbir export/audit
        # yazmaz. Herhangi bir hata burada YUTULMAZ-gizlenmez -- fail-closed
        # geregi kullaniciya gorunur bir uyari olarak gosterilir, sayfanin
        # geri kalani (COT RAPORU bolumu) bundan ETKILENMEZ.
        try:
            import sys as _sys
            from pathlib import Path as _Path

            _cot_unwind_dir = _Path(__file__).resolve().parent / "cot_unwind"
            if str(_cot_unwind_dir) not in _sys.path:
                _sys.path.insert(0, str(_cot_unwind_dir))

            import cot_unwind_ui_card as _cot_unwind_ui_card

            _cot_unwind_ui_card.render_unwind_card(selected_product)
        except Exception as _e:
            st.warning(f"⚠️ COT Unwind karti yuklenemedi: {_e}")

        st.markdown(
            f'<h3>📊 COT RAPORU: <span class="cta-code-white">{selected_product}</span></h3>',
            unsafe_allow_html=True,
        )

        try:
            from sources.merkez_cot_loader import load_merkez_snapshot
            load_merkez_snapshot()
        except Exception as _e:
            st.caption(f"⚠️ MERKEZ tazeleme uyarısı: {_e}")

        cot_records = load_cot_for_product(selected_product)

        if not cot_records:
            st.caption(f"{selected_product} için COT kaydı bulunamadı.")
        else:
            cot = next((c for c in cot_records if c.get("metadata", {}).get("categories")), cot_records[0])
            metadata = cot.get("metadata", {}) if isinstance(cot.get("metadata"), dict) else {}
            categories = metadata.get("categories", {})
            interp = metadata.get("interpreter", {})
            report_type = metadata.get("report_type", "TFF")
            report_date = metadata.get("report_date", "")
            oi = metadata.get("open_interest", 0)

            st.caption(f"📅 {report_date} | CFTC {report_type} Raporu")

            yon = interp.get("cot_yon", "?")
            momentum = interp.get("momentum", "?")
            consensus = interp.get("consensus", "?")
            non_rep = interp.get("non_reportable", "YOK")

            col_a, col_b, col_c = st.columns(3)
            with col_a:
                st.metric("Yön", yon)
            with col_b:
                st.metric("Momentum", momentum)
            with col_c:
                st.metric("Konsensüs", consensus)

            # EKLENDI (2026-12-12, Reis'in onayladigi FX/Tahvil Farki/Rollover
            # eklentisi -- orijinal istegin "CTA ERHAN: ters-kotasyon-duzeltmeli
            # (6J/6C/6S) COT+tahvil-farki uyumu" maddesi): MERKEZ'in
            # fx_bond_spread_calculator.py'sinin hesapladigi HAM spread verisi
            # (sources/fx_bond_spread_loader.py uzerinden, YENI mount YOK, var
            # olan /mnt/merkez_health koprusu tekrar kullanildi) burada CTA
            # ERHAN'in ZATEN hesaplamis oldugu COT yonu (yon degiskeni) ile
            # karsilastirilip TEK bir "uyumlu/celiskili" ozeti olarak gosterilir.
            # Ekonomik yorum metni BURADA uretilir (HAZNEDAR'daki ayni
            # mantigin, Reis'in ayri ayri onayladigi ayni 3 kuralla, CTA
            # ERHAN'a ozel COT-uyumu eklenmis hali) -- MERKEZ'de yorum YOK,
            # sadece ham sayi. Fail-closed: pair eslesmesi yoksa (orn. 6N) veya
            # veri eksikse panel sessizce "Veri Yok" gosterir, hata firlatmaz.
            # DUZELTME (2026-12-12, 2. kez): bu blok bir onceki turda (KARAR
            # MOTORU fragment + izleme listesi degisikligi sirasinda) yanlislikla
            # SILINMISTI -- eski (FX panelsiz) bir yerel kopya uzerine insa
            # edilip commit edilmis, boylece bu panel kaybolmustu. Burada
            # AYNEN (icerik DEGISTIRILMEDEN) geri eklendi.
            try:
                from sources.fx_bond_spread_loader import get_pair_spread, read_fx_bond_spreads, FUTURES_CODE_TO_PAIR

                _fx_pair_code = FUTURES_CODE_TO_PAIR.get(selected_product.upper().strip())
                if _fx_pair_code:
                    _fx_bs = get_pair_spread(selected_product)
                    st.markdown("##### 🧭 FX / Tahvil Farkı Uyumu")
                    if not _fx_bs:
                        st.caption("❔ Veri Yok — MERKEZ'den bu parite için tahvil farkı verisi henüz gelmedi.")
                    else:
                        _conv = _fx_bs.get("direction_convention")
                        _bs = _fx_bs.get("bond_spread") or {}
                        _level = _bs.get("level_diff")
                        _delta = _bs.get("delta_diff")
                        _us_delta = _bs.get("us_delta_value")
                        _tenor = _bs.get("tenor_used", "?")
                        _tenor_note = _bs.get("tenor_note")

                        # Tahvil tarafinin USD yonu: DXY'de (tek bacak) ABD
                        # 2Y'nin kendi momentumu (delta), digerlerinde
                        # seviye farkinin (level_diff) isareti -- ikisi de
                        # MERKEZ'in zaten hesapladigi sayilar, burada yeni
                        # bir esik/hesap UYDURULMUYOR.
                        _usd_lehine_bond = None
                        if _fx_pair_code == "DXY":
                            if _us_delta is not None and _us_delta != 0:
                                _usd_lehine_bond = _us_delta > 0
                        elif _level is not None and _level != 0:
                            _usd_lehine_bond = _level > 0

                        # COT yonunun USD yonune cevrimi: DXY kontrati
                        # dogrudan USD uzerine (YUKSELIS=USD lehine); diger
                        # butun kodlar (6E/6B/6J/6A/6C/6S) YABANCI paranin
                        # futures'i oldugu icin ters cevriliyor (YUKSELIS=
                        # yabanci para lehine=USD aleyhine) -- bu, CME'nin
                        # kendi kontrat tanimindan gelen bir GERCEK, yeni bir
                        # kural degil.
                        _usd_lehine_cot = None
                        if yon == "YUKSELIS":
                            _usd_lehine_cot = (_fx_pair_code == "DXY")
                        elif yon == "DUSUS":
                            _usd_lehine_cot = (_fx_pair_code != "DXY")

                        if _usd_lehine_bond is None or _usd_lehine_cot is None:
                            st.caption("⚪ Uyum: Yetersiz Veri (COT nötr veya tahvil farkı eksik)")
                        elif _usd_lehine_bond == _usd_lehine_cot:
                            st.success("🟢 Uyum: UYUMLU — COT yönü ve tahvil farkı aynı USD yönünü işaret ediyor.")
                        else:
                            st.warning("🟡 Uyum: ÇELİŞKİLİ — COT yönü ve tahvil farkı farklı USD yönü işaret ediyor; temkinli yorumlayın.")

                        if _level is not None:
                            st.caption(f"📐 Tahvil Farkı ({_tenor}): {_level:+.2f} (Δ {_delta:+.2f})" if _delta is not None else f"📐 Tahvil Farkı ({_tenor}): {_level:+.2f}")
                        else:
                            st.caption(f"📐 Tahvil Farkı ({_tenor}): Veri Yok — {_bs.get('foreign_status', 'MISSING')}")
                        if _tenor_note:
                            st.caption(f"ℹ️ {_tenor_note}")

                        _roll = _fx_bs.get("rollover") or {}
                        if _roll.get("near_rollover_window_7d"):
                            st.warning(
                                f"⚠️ Rollover penceresi (~{_roll.get('days_left')} gün, yaklaşık son işlem tarihi "
                                f"{_roll.get('estimated_last_trade_date_approx')}) — vadeli fiyat/hacim yerine spot "
                                f"grafiği esas alın, olası likidite incelmesine dikkat edin."
                            )

                        _cross = _fx_bs.get("commodity_cross")
                        if _cross:
                            st.caption(f"🛢️ Emtia Çapraz Kontrol: {_cross.get('label', '?')} = {_cross.get('price', 'Veri Yok')}")

                        _dw = (read_fx_bond_spreads() or {}).get("dollar_wind_fact")
                        if isinstance(_dw, dict) and _dw.get("status") == "OK":
                            _tot = _dw.get("total_pairs_with_data") or 0
                            _strong = _dw.get("usd_strong_signal_count") or 0
                            _weak = _dw.get("usd_weak_signal_count") or 0
                            if _tot >= 3 and (_strong >= _tot - 1 or _weak >= _tot - 1):
                                st.caption(
                                    f"🌬️ Toplam USD Maruziyeti: {max(_strong, _weak)}/{_tot} parite aynı yönde — "
                                    "bu tek başına bir al/sat sinyali değil, aynı yönlü pozisyon birikimi riski uyarısıdır."
                                )
            except Exception as _e:
                st.caption(f"⚠️ FX/Tahvil farkı paneli hatası: {_e}")

            # DUZELTME (2026-11-12, Reis'in "ham kod cikiyor" bulgusu):
            # ESKIDEN bu uyari, sources/cot_interpreter.py'nin ic degisken
            # adini (orn. "TERS_INDIKATOR_UYARI_ASIRI_IYIMSER") DOGRUDAN
            # ekrana basiyordu -- Turkce bir cumle degil, programin kendi
            # sabit adi. CTA RADARI'deki DURUM etiketiyle AYNI hata sinifi
            # (ham/cevrilmemis kod gorunmesi), burada da ayni disiplinle
            # duzeltildi: anlamli, Turkce bir aciklamaya cevriliyor.
            NON_REPORTABLE_TR = {
                "TERS_INDIKATOR_UYARI_ASIRI_IYIMSER": (
                    "Küçük yatırımcı (Non-Reportable) aşırı iyimser ve "
                    "pozisyonunu artırıyor — tarihsel olarak bu bir ters "
                    "(contrarian) uyarı sinyalidir."
                ),
                "TERS_INDIKATOR_UYARI_ASIRI_KOTUMSER": (
                    "Küçük yatırımcı (Non-Reportable) aşırı kötümser ve "
                    "pozisyonunu artırıyor (şortluyor) — tarihsel olarak "
                    "bu bir ters (contrarian) uyarı sinyalidir."
                ),
                "TERS_INDIKATOR_UYARI_POZITIF": (
                    "Küçük yatırımcı (Non-Reportable) net pozitif (long) "
                    "pozisyonda."
                ),
                "TERS_INDIKATOR_UYARI_NEGATIF": (
                    "Küçük yatırımcı (Non-Reportable) net negatif (short) "
                    "pozisyonda."
                ),
            }

            if "TERS_INDIKATOR" in non_rep:
                st.warning(f"⚠️ TERS İNDİKATÖR: {NON_REPORTABLE_TR.get(non_rep, non_rep)}")
            elif non_rep == "NOTR":
                st.info("ℹ️ Non-Reportable: Nötr")
            elif non_rep == "YOK":
                st.caption("ℹ️ Non-Reportable verisi yok.")

            # DUZELTME (2026-12-07, Reis talebi -- COT spread/Net-OI gostergesi):
            # sources/cot_spread_interpreter.py'nin ciktisi (Leveraged Funds/
            # Managed Money'nin spread + Net Pozisyon vs Open Interest 4+1
            # senaryo matrisi). Fail-closed: veri yoksa "Veri Yok" gosterilir,
            # ASLA 0/uydurma deger degil.
            st.markdown("##### 🧭 Spread / Net-OI Göstergesi")
            spread_interp = metadata.get("spread_interpreter") or {}
            SENARYO_TR = {
                "TAZE_GIRIS": ("🟢 Taze Giriş", "Net ve Açık Pozisyon birlikte artıyor — yeni yönlü para giriyor."),
                "KISA_KAPATMA": ("🟡 Kısa Kapatma", "Net artıyor ama Açık Pozisyon azalıyor — pozisyon kapanışı (short covering), taze para değil."),
                "TAZE_KISA_BASKISI": ("🔴 Taze Kısa Baskısı", "Net ve Açık Pozisyon ters yönde: net azalırken OI artıyor — yeni şort baskısı."),
                "KALDIRAC_AZALTMA": ("🟠 Kaldıraç Azaltma", "Net ve Açık Pozisyon birlikte azalıyor — pozisyon kapatma/de-leveraging."),
                "IKI_YONLU_SIKISMA": ("⚡ İki Yönlü Sıkışma", "Net neredeyse sabit ama Açık Pozisyon hızla artıyor — henüz yönsüz, kırılım öncesi sıkışma (en kolay kaçırılan senaryo)."),
                "NOTR": ("⚪ Nötr", "Belirgin bir senaryo tespit edilemedi."),
                "VERI_YOK": ("❔ Veri Yok", "Önceki hafta veya Açık Pozisyon verisi eksik — senaryo hesaplanamıyor."),
            }
            METRIK_TR = {
                "DEGISIM": "Spread Değişimi (1. öncelik)",
                "TRADER_SAYISI": "Trader Sayısı Değişimi (2. öncelik)",
                "OI_YUZDESI": "Open Interest Yüzdesi (3. öncelik)",
                "VERI_YOK": "Veri Yok",
            }
            if not spread_interp or spread_interp.get("spread_score") is None:
                st.caption("❔ Veri Yok — bu hafta için spread/Net-OI hesaplanamadı (eksik alan veya ilk hafta).")
            else:
                scen_label, scen_desc = SENARYO_TR.get(spread_interp.get("net_oi_scenario", "VERI_YOK"), ("❔ Bilinmiyor", ""))
                # FAZ_B_3_TAZE_GIRIS_GATE_V1 (Reis talebi, Faz B madde 3): MM spread'i
                # cozulurken veya spread/net orani siserken "Taze Giris" temiz
                # haliyle basilmiyor -- kapi tetiklenmisse ayni veriyle uyari +
                # sebep gosteriliyor, yeni bir metin/esik UYDURULMUYOR (sebep
                # zaten sources/cot_spread_interpreter.py'de hesaplandi).
                if spread_interp.get("taze_giris_gated"):
                    scen_label = "⚠️ " + scen_label.split(" ", 1)[-1] + " (Kilitli)"
                    scen_desc = (
                        f"{scen_desc} ANCAK bu hafta çelişkili sinyal var "
                        f"({spread_interp.get('taze_giris_gate_reason')}) — 'taze' iddiası "
                        "BASKILANDI, conviction artırılmadı."
                    )
                col_s1, col_s2, col_s3 = st.columns(3)
                with col_s1:
                    st.metric("Net/OI Senaryosu", scen_label)
                with col_s2:
                    st.metric("Kullanılan Öncelik", METRIK_TR.get(spread_interp.get("used_metric", "VERI_YOK"), "?"))
                with col_s3:
                    st.metric("COT Skoruna Katkı", f"{spread_interp.get('spread_score'):+.3f}")
                st.caption(f"ℹ️ {scen_desc}")
                spread_val = spread_interp.get("spread_now")
                conviction = spread_interp.get("conviction")
                st.caption(
                    f"🎯 {spread_interp.get('primary_category', '?')} — "
                    f"Spread: {spread_val:,.0f}" if isinstance(spread_val, (int, float)) else
                    f"🎯 {spread_interp.get('primary_category', '?')} — Spread: Veri Yok"
                )
                if conviction is not None:
                    st.caption(f"💪 Kararsız-para yoğunluğu (conviction): {conviction:.2f} / 0.50")

                # FAZ_C_12_KART_ORANLARI_V1 (Reis talebi, Faz C madde 12): Net/OI (%)
                # ve Spread/|Net| oranlari ana karta eklendi -- ESKIDEN
                # sadece asagidaki "Kategori Detaylari" tablosunda (her
                # kategori icin ayri ayri) vardi, birincil kategori (bu
                # kartin kendisi) icin ozetlenmis halde YOKTU. YENI bir
                # hesap/format UYDURULMADI: Spread/|Net| zaten spread_
                # to_net'in kendi hesapladigi "ratio" alani (sources/
                # cot_spread_interpreter.py::compute_spread_to_net_trend),
                # Net/OI (%) asagidaki Kategori Detaylari tablosuyla
                # AYNI formul (net/oi, isaretli, kirpilmamis).
                _prim_cat = spread_interp.get("primary_category")
                _prim_data = (categories or {}).get(_prim_cat) or {}
                _prim_net = _prim_data.get("net")
                if _prim_net is None:
                    _prim_net = (_prim_data.get("long") or 0) - (_prim_data.get("short") or 0)
                _net_oi_pct = (_prim_net / oi) if (oi and _prim_net is not None) else None
                _spread_net_x = (spread_interp.get("spread_to_net") or {}).get("ratio")
                col_r1, col_r2 = st.columns(2)
                with col_r1:
                    st.metric("Net/OI (%)", f"{_net_oi_pct * 100:+.1f}%" if _net_oi_pct is not None else "Veri Yok")
                with col_r2:
                    st.metric("Spread/|Net|", f"{_spread_net_x:.2f}x" if _spread_net_x is not None else "Veri Yok")

            # DUZELTME (2026-12-08, 19. tur, Reis talebi): Spread'in (Leveraged
            # Funds/Managed Money sinifi) kendi SAYISAL degeri ve haftalik
            # degisimi (yukselis/dusus oku ile) son 4 haftaya kadar goster.
            # Her evidence.db kaydinin KENDI spread_interpreter'i zaten
            # sources/merkez_cot_loader.py tarafindan o haftaya ozel
            # (kendi onceki haftasiyla) hesaplanip saklaniyor -- burada yeni
            # bir hesap UYDURULMUYOR, sadece gecmis kayitlardan okunuyor.
            st.markdown('<h5 style="color:#30D5C8;">📈 Spread Haftalık Trend (Leveraged Funds / Managed Money)</h5>', unsafe_allow_html=True)
            # EKLENDI (2026-12-08, Reis talebi -- Futures Only/Combined
            # secimi): MERKEZ artik urun kategorisine gore (Endeks->
            # Combined, Emtia/Enerji/Metal/Tahvil->Futures Only) dogru
            # CFTC rapor varyantini cekiyor; hangisinin kullanildigi en
            # guncel kayittan (varsa) okunup kucuk bir not olarak gosterilir
            # -- yeni bir secim/hesap burada YAPILMAZ, sadece MERKEZ'in
            # zaten yaptigi secim yansitilir.
            if cot_records:
                _latest_meta = cot_records[0].get("metadata", {}) if isinstance(cot_records[0].get("metadata"), dict) else {}
                _rvariant = _latest_meta.get("report_variant")
                if _rvariant == "COMBINED":
                    st.caption("🧭 Kaynak: CFTC Combined (Futures & Options) raporu")
                elif _rvariant == "FUTURES_ONLY":
                    st.caption("🧭 Kaynak: CFTC Futures Only raporu")
            _trend_rows = []
            for _rec in cot_records[:5]:
                _rmeta = _rec.get("metadata", {}) if isinstance(_rec.get("metadata"), dict) else {}
                _rdate = _rmeta.get("report_date", "?")
                _rspread = _rmeta.get("spread_interpreter") or {}
                _trend_rows.append((_rdate, _rspread.get("spread_now"), _rspread.get("spread_change")))

            if not _trend_rows or all(_r[1] is None for _r in _trend_rows):
                st.caption("❔ Veri Yok — geçmiş hafta spread kaydı bulunamadı.")
            else:
                _chips = []
                for _rdate, _sv, _sc in _trend_rows[:4]:
                    if _sv is None:
                        _chips.append(f'<span style="color:#666;">{_rdate}: Veri Yok</span>')
                        continue
                    if _sc is None or _sc == 0:
                        _arrow, _acolor = "→", "#CCCCCC"
                    elif _sc > 0:
                        _arrow, _acolor = "▲", "#00E676"
                    else:
                        _arrow, _acolor = "▼", "#FF3B3B"
                    _chips.append(
                        f'<span style="color:#DDD;font-size:14px;">{_rdate}: <b style="color:#FFF;font-size:22px;">{_sv:,.0f}</b> '
                        f'<span style="color:{_acolor};font-weight:900;font-size:20px;">{_arrow}</span></span>'
                    )
                st.markdown(
                    '<div style="display:flex;flex-wrap:wrap;gap:16px;background:#0a0a0a;'
                    'border:1px solid #1E4FA8;border-radius:4px;padding:10px 14px;margin:6px 0;'
                    'align-items:center;">'
                    + " &nbsp;|&nbsp; ".join(_chips) + "</div>",
                    unsafe_allow_html=True,
                )

                # DUZELTME (2026-12-08, 20. tur, Reis talebi): ayni haftalik
                # satirin bir de YUZDELIK degisim hali -- onceki haftaya gore
                # (_sv - _sc) = onceki haftanin ham degeri oldugu icin yeni bir
                # veri kaynagina/esige ihtiyac yok, sadece zaten var olan
                # spread_now/spread_change'den turetilen bir oran.
                _pct_chips = []
                for _rdate, _sv, _sc in _trend_rows[:4]:
                    if _sv is None or _sc is None:
                        _pct_chips.append(f'<span style="color:#666;">{_rdate}: Veri Yok</span>')
                        continue
                    _prev_sv = _sv - _sc
                    if not _prev_sv:
                        _pct_chips.append(f'<span style="color:#666;">{_rdate}: Veri Yok</span>')
                        continue
                    _pct = (_sc / _prev_sv) * 100
                    if _pct > 0:
                        _arrow, _acolor = "▲", "#00E676"
                    elif _pct < 0:
                        _arrow, _acolor = "▼", "#FF3B3B"
                    else:
                        _arrow, _acolor = "→", "#CCCCCC"
                    _pct_chips.append(
                        f'<span style="color:#DDD;font-size:14px;">{_rdate}: '
                        f'<span style="color:{_acolor};font-weight:800;font-size:20px;">{_pct:+.2f}% {_arrow}</span></span>'
                    )
                st.markdown(
                    '<div style="display:flex;flex-wrap:wrap;gap:16px;background:#0a0a0a;'
                    'border:1px solid #1E4FA8;border-radius:4px;padding:10px 14px;margin:0 0 6px 0;'
                    'align-items:center;">'
                    + " &nbsp;|&nbsp; ".join(_pct_chips) + "</div>",
                    unsafe_allow_html=True,
                )
                # DEGISTIRILDI (2026-12-08, Reis talebi -- "yazilari detay
                # sayfasina gizle, rakamlari buyult"): bu iki aciklama metni
                # SILINMEDI, sadece Pano'da yaptigimiz gibi bir "Detay"
                # expander'ina tasindi; rakam kutucuklari yukarida buyutuldu.
                with st.expander("📋 Detay (Spread Haftalık Trend açıklaması)", expanded=False):
                    st.caption(
                        "ℹ️ Buradaki sayı (ör. 54.705), Leveraged Funds/Managed Money sınıfının o haftaki "
                        "CFTC COT raporunda bildirdiği SPREAD kontrat sayısıdır — aynı tacirin aynı anda "
                        "tuttuğu offsetting (dengeleyici) long+short pozisyon adedi. Yön ya da dolar "
                        "değeri değil, sadece kaç kontratın \"spread\" pozisyonunda tutulduğunu gösterir. "
                        "Alttaki yüzde, bu sayının bir önceki haftaya göre değişim oranıdır."
                    )
                    st.caption(
                        "ℹ️ Spread'in kendisi yönsüz bir ölçüdür (aynı tacirin aynı anda tuttuğu "
                        "offsetting long+short — \"kararsız para\"). Artışı/azalışı TEK BAŞINA fiyatın "
                        "yönünü göstermez — mevcut Net/OI yönüne ne kadar GÜVENİLMESİ gerektiğini "
                        "(conviction çarpanı) belirler: spread sert değişiyorsa net/OI'nin işaret ettiği "
                        "yön daha \"taze\"/güçlü sayılır (yukarıdaki COT Skoruna Katkı ve conviction "
                        "değerlerine yansır). Net neredeyse sabitken Open Interest hızla artıyorsa "
                        "(İKİ YÖNLÜ SIKIŞMA senaryosu) bu, henüz yönsüz ama potansiyel bir kırılımın "
                        "habercisi olarak işaretlenir."
                    )

            # EKLENDI (2026-12-08, Reis'in ucuncu COT-Spread metni --
            # "eksikleri eksiksiz uygula, metine sadik kal" talebi):
            # cot_spread_interpreter.py'nin yeni 8 analizi (grup odagi,
            # duygu analizi, spread-to-net trendi, roll-over baglami,
            # whale kontrolu, unwinding siniflandirmasi, spread ekstremitesi,
            # 0DTE stratejisi). EKRANDA TAM OLARAK NEREYE/HANGI PANELE
            # konulacagi Reis'le AYRICA kararlastirilacak -- simdilik hepsi
            # TEK, acikca etiketlenmis bir blokta, mevcut Spread/Net-OI
            # gostergesinin hemen altinda, kolayca tasinabilir sekilde.
            st.markdown('<h5 style="color:#30D5C8;">🔬 Gelişmiş Spread Analizi — Pano</h5>', unsafe_allow_html=True)
            if not spread_interp or spread_interp.get("spread_score") is None:
                st.caption("❔ Veri Yok — bu bölüm için yeterli spread verisi yok.")
            else:
                # EKLENDI (2026-12-08, Reis'in "rakama dokecek bir pano"
                # talebi): asagidaki metrik kutucuklari, ZATEN hesaplanmis
                # olan ayni sozluklerden (group_focus/sentiment_check/
                # spread_to_net/rollover_context/whale_check/
                # unwinding_classification/spread_extremity/
                # zero_dte_strategy) okunuyor -- hicbir yeni esik/sayi
                # UYDURULMADI, sadece zaten var olan rakamlar/etiketler
                # kompakt kutucuklara tasindi. Tam metin aciklamalar
                # asagidaki "Detay" expander'ina tasindi, SILINMEDI.
                _gf = spread_interp.get("group_focus") or {}
                _d = _gf.get("DEALER_INTERMEDIARY") or {}
                _am = _gf.get("ASSET_MANAGER") or {}
                _lf = _gf.get("LEVERAGED_FUNDS") or {}

                def _fmt_num(v, suffix=""):
                    return f"{v:,.0f}{suffix}" if v is not None else "Veri Yok"

                def _fmt_delta(v, suffix=""):
                    return f"{v:+,.0f}{suffix}" if v is not None else None

                def _fmt_pct(v):
                    return f"%{v * 100:.1f}" if v is not None else "Veri Yok"

                row1 = st.columns(3)
                row1[0].metric(
                    "🏦 Dealer/Interm. (Trader Sayısı)",
                    _fmt_num(_d.get("traders_spread_now")),
                    _fmt_delta(_d.get("traders_spread_change")),
                )
                row1[1].metric(
                    "💼 Asset Manager (Spread/OI %)",
                    _fmt_pct(_am.get("pct_of_oi_now")),
                    _am.get("trend") if _am.get("trend") not in (None, "VERI_YOK") else None,
                )
                row1[2].metric(
                    "🎯 Leveraged Funds (Spread)",
                    _fmt_num(_lf.get("spread_now")),
                    _fmt_delta(_lf.get("spread_change")),
                )

                _sent = spread_interp.get("sentiment_check") or {}
                _s2n = spread_interp.get("spread_to_net") or {}
                _roll = spread_interp.get("rollover_context") or {}
                _sent_label = {
                    "YONLU_TAAHHUT": "Yönlü Taahhüt", "KARARSIZ": "Kararsız", "DENGELI": "Dengeli",
                }.get(_sent.get("sentiment"), "Veri Yok")
                _roll_val = {True: "Vade Sonu (Evet)", False: "Vade Dışı"}.get(_roll.get("in_rollover_window"), "Veri Yok")

                row2 = st.columns(3)
                row2[0].metric(
                    "🧭 Duygu Analizi",
                    _sent_label,
                    (f"Spread {_fmt_pct(_sent.get('spread_norm'))} / Net {_fmt_pct(_sent.get('net_norm'))}"
                     if _sent.get("sentiment") not in (None, "VERI_YOK") else None),
                )
                row2[1].metric(
                    "📐 Spread/Net Oranı",
                    f"{_s2n['ratio']}" if _s2n.get("ratio") is not None else "Veri Yok",
                    _s2n.get("trend") if _s2n.get("trend") not in (None, "VERI_YOK") else None,
                )
                row2[2].metric("📅 Vade/Roll-Over", _roll_val)

                _whale = spread_interp.get("whale_check") or {}
                _unwind = spread_interp.get("unwinding_classification") or {}
                _ext = spread_interp.get("spread_extremity") or {}
                _unwind_label = {
                    "AGRESIF_AYI_PIYASASI": "Agresif Ayı", "KISA_KAPATMA_PANIK": "Kısa Kapatma/Panik",
                    "BELIRSIZ_AZALMA": "Belirsiz Azalma", "UNWIND_YOK": "Çözülme Yok",
                }.get(_unwind.get("classification"), "Veri Yok")

                row3 = st.columns(3)
                row3[0].metric(
                    "🐋 Whale Uyarısı",
                    "VAR ⚠️" if _whale.get("whale_warning") else ("Yok" if _whale.get("status") != "VERI_YOK" else "Veri Yok"),
                )
                row3[1].metric("🌊 Spread Çözülmesi", _unwind_label)
                row3[2].metric(
                    "🗜️ Spread Yığılması (Pile-Up)",
                    f"%{_ext['spread_extremity_level']:.0f}" if _ext.get("status") == "OK" else f"{_ext.get('weeks_available', 0)}/4 hafta",
                )

                _dte = spread_interp.get("zero_dte_strategy") or {}
                _dte_label = {
                    "FIYATLA_UYUMSUZ": "Short (Fiyatla Uyumsuz)", "HIZLA_AZALAN": "Breakout/Momentum",
                    "YUKSEK_ARTAN": "Reversal",
                }.get(_dte.get("strategy"), "Veri Yok")

                # DUZELTME (2026-12-16, Reis talebi -- GEX koprusu): GEX
                # verisi merkez_cme_gex servisinden geliyor (bkz.
                # sources/gex_loader.py). "Çakışma" (confluence) esikleri
                # Reis'e AskUserQuestion ile soruldu ve onaylandi (%1
                # yakinlik, >=80/<=20 spread ekstremitesi) -- bkz.
                # sources/cot_spread_interpreter.py'deki
                # compute_gex_spread_confluence() ve GEX_PROXIMITY_PCT_
                # THRESHOLD / GEX_SPREAD_EXTREMITY_HIGH/LOW sabitleri.
                _gex = get_gex_data(selected_product)
                _conf = spread_interp.get("gex_spread_confluence") or {}

                row4 = st.columns(2)
                row4[0].metric("⚡ 0DTE Altın Kural", _dte_label)
                if _gex:
                    _net_gex_v = _gex.get("net_gex")
                    row4[1].metric(
                        "🧲 GEX Rejimi",
                        _gex.get("gex_regime") or "Veri Yok",
                        (f"Net GEX {_net_gex_v:+,.0f}" if isinstance(_net_gex_v, (int, float)) else None),
                    )
                else:
                    row4[1].metric("🧲 GEX + Spread Çakışması", "Bağlı Değil")

                _CONF_LABEL_TR = {
                    "VERI_YOK": "Veri Yok",
                    "MIKNATIS_UZAK": "Uzak — Çakışma Yok",
                    "YAKIN_SPREAD_VERI_YOK": "Yakın (Spread Verisi Yetersiz)",
                    "MIKNATIS_YAKIN_YUKSEK_SPREAD": "🧲 Mıknatıs Etkisi (Yüksek Spread)",
                    "MIKNATIS_YAKIN_DUSUK_SPREAD": "Yakın ama Zayıf (Düşük Spread)",
                    "YAKIN_NOTR_SPREAD": "Yakın (Nötr Spread)",
                }
                if _conf.get("confluence") and _conf["confluence"] != "VERI_YOK":
                    row4b = st.columns(1)
                    row4b[0].metric(
                        "🧲 GEX + Spread Çakışması",
                        _CONF_LABEL_TR.get(_conf["confluence"], _conf["confluence"]),
                        (f"{_conf.get('yakin_seviye')} — %{_conf.get('yakinlik_yuzde')}" if _conf.get("yakin_seviye") else None),
                    )

                if _gex:
                    # DUZELTME (2026-12-16, Reis'in canli testinde bulundu --
                    # NG/RB gibi kucuk fiyatli urunlerde _fmt_num'un .0f
                    # yuvarlamasi 4.05/3.6/4.15 gibi gercek strike'lari hepsini
                    # "4"e dusuruyordu). Strike/wall degerleri pozisyon
                    # SAYISI degil FIYAT oldugu icin ayri, 2 ondalikli bir
                    # bicimleyici kullaniliyor -- yeni bir esik/format
                    # UYDURULMUYOR, sadece dogru hassasiyet geri getiriliyor.
                    def _fmt_strike(v):
                        return f"{v:,.2f}" if isinstance(v, (int, float)) else "Veri Yok"

                    row5 = st.columns(3)
                    row5[0].metric("📞 Call Wall", _fmt_strike(_gex.get("call_wall")))
                    row5[1].metric("📱 Put Wall", _fmt_strike(_gex.get("put_wall")))
                    row5[2].metric("🧲 Magnet/Pin Strike", _fmt_strike(_gex.get("magnet_strike")))

                with st.expander("📋 Detay (metin açıklamaları)", expanded=False):
                    if _gf:
                        st.markdown("**Oyuncu Grubuna Göre Odak Yorumu**")
                        _gf_order = [
                            ("DEALER_INTERMEDIARY", "🏦 Dealer/Interm. (odak: Trader Sayısı)"),
                            ("ASSET_MANAGER", "💼 Asset Manager (odak: OI Yüzdesi)"),
                            ("LEVERAGED_FUNDS", "🎯 Leveraged Funds (odak: Pozisyon & Değişim)"),
                        ]
                        for _gk, _glabel in _gf_order:
                            _g = _gf.get(_gk) or {}
                            _gy = _g.get("yorum")
                            if _gy and _gy != "Veri Yok":
                                st.caption(f"**{_glabel}:** {_gy}")

                    if _sent.get("sentiment") and _sent["sentiment"] != "VERI_YOK":
                        _sent_icon = {"YONLU_TAAHHUT": "➡️", "KARARSIZ": "🌀", "DENGELI": "⚖️"}.get(_sent["sentiment"], "ℹ️")
                        st.caption(f"{_sent_icon} **Duygu Analizi:** {_sent.get('yorum', '')}")

                    if _s2n.get("trend") and _s2n["trend"] != "VERI_YOK":
                        st.caption(f"📐 **Spread/Net Oranı ({_s2n.get('ratio')}):** {_s2n.get('yorum', '')}")

                    if _roll.get("in_rollover_window") is not None:
                        st.caption(f"📅 **Vade/Roll-Over:** {_roll.get('yorum', '')}")

                    if _whale.get("whale_warning"):
                        st.warning(f"🐋 **Whale Stratejisi Uyarısı:** {_whale.get('yorum', '')}")

                    if _unwind.get("classification") not in (None, "VERI_YOK", "UNWIND_YOK"):
                        st.caption(f"🌊 **Spread Çözülmesi:** {_unwind.get('yorum', '')}")

                    if _ext.get("status") == "OK":
                        st.caption(
                            f"🗜️ **Spread Yığılması (Pile-Up):** %{_ext['spread_extremity_level']:.0f} "
                            f"(son {_ext['weeks_available']} hafta içindeki yüzdelik dilim — kendi tarihine göre ne kadar ekstrem)."
                        )
                    else:
                        st.caption(f"🗜️ **Spread Yığılması (Pile-Up):** ⏳ Oluşuyor ({_ext.get('weeks_available', 0)}/4 hafta).")

                    if _dte.get("strategy") and _dte["strategy"] not in ("VERI_YOK", "NOTR"):
                        st.caption(
                            f"⚡ **0DTE Altın Kural ({_dte.get('piyasa_karakteri', '')}):** {_dte.get('oneri', '')}"
                        )

                    if _gex:
                        # DUZELTME (2026-12-16, Reis'in canli testinde bulundu --
                        # ayni .0f yuvarlama sorunu bu aciklama satirinda da
                        # vardi). Strike/wall degerleri burada da 2 ondalikli
                        # gosteriliyor -- yeni bir format UYDURULMUYOR, row5
                        # ile ayni disiplin tekrar kullaniliyor.
                        def _fmt_strike_caption(v):
                            return f"{v:,.2f}" if isinstance(v, (int, float)) else "Veri Yok"

                        st.caption(
                            f"🧲 **GEX + Spread Çakışması (Magnet Effect):** Veri bağlandı "
                            f"(merkez_cme_gex) — Rejim: {_gex.get('gex_regime', '?')}, "
                            f"Net GEX: {_fmt_num(_gex.get('net_gex'))}, "
                            f"Call Wall: {_fmt_strike_caption(_gex.get('call_wall'))}, "
                            f"Put Wall: {_fmt_strike_caption(_gex.get('put_wall'))}, "
                            f"Magnet/Pin: {_fmt_strike_caption(_gex.get('magnet_strike'))}."
                        )
                        if _conf.get("confluence") and _conf["confluence"] != "VERI_YOK":
                            # GENISLETME (2026-12-16, Reis onayli esikler --
                            # AskUserQuestion ile soruldu: %1 yakinlik,
                            # >=80/<=20 spread ekstremitesi). Yorum metni
                            # sources/cot_spread_interpreter.py'deki
                            # compute_gex_spread_confluence()'dan geliyor,
                            # burada YENIDEN UYDURULMUYOR.
                            if _conf["confluence"] == "MIKNATIS_YAKIN_YUKSEK_SPREAD":
                                st.warning(f"🧲 **Mıknatıs Etkisi:** {_conf.get('yorum', '')}")
                            else:
                                st.caption(f"🧲 **Çakışma Analizi:** {_conf.get('yorum', '')}")
                    else:
                        st.caption("🧲 **GEX + Spread Çakışması (Magnet Effect):** Bu ürün için GEX verisi bulunamadı (merkez_cme_gex bu ürünü izlemiyor olabilir).")

            st.markdown('<h5 style="color:#30D5C8;">Kategori Detayları</h5>', unsafe_allow_html=True)
            if report_type == "TFF":
                cat_order = ["DEALER_INTERMEDIARY", "ASSET_MANAGER", "LEVERAGED_FUNDS", "OTHER_REPORTABLES", "NON_REPORTABLE"]
            else:
                cat_order = ["PRODUCER_MERCHANT", "SWAP_DEALER", "MANAGED_MONEY", "OTHER_REPORTABLE", "NON_REPORTABLE"]

            cat_labels = {
                "DEALER_INTERMEDIARY": "🏦 Dealer/Interm.",
                "ASSET_MANAGER": "💼 Asset Manager",
                "LEVERAGED_FUNDS": "🎯 Leveraged Funds",
                "OTHER_REPORTABLES": "👥 Other Reportables",
                "PRODUCER_MERCHANT": "🌾 Producer/Merchant",
                "SWAP_DEALER": "🔄 Swap Dealer",
                "MANAGED_MONEY": "💰 Managed Money",
                "OTHER_REPORTABLE": "👥 Other Reportable",
                "NON_REPORTABLE": "⚠️ Non-Reportable",
            }

            # DUZELTME (2026-12-08, Reis talebi -- kategori tablosunu
            # genisletme): Long/Short/Net yapisi korunuyor, ekleniyor:
            # Delta Long/Short/Net (onceki haftaya gore), Spread (zaten
            # export'ta var, sadece gosterilmiyordu), Spread/|Net| ve
            # Net/OI oranlari, Trader sayilari. Payda sifir/veri yoksa
            # (fail-closed) "—" basilir, ASLA 0/uydurma deger degil.
            _net_chg = interp.get("change_by_category", {}) or {}
            _long_chg = interp.get("long_change_by_category", {}) or {}
            _short_chg = interp.get("short_change_by_category", {}) or {}

            # DUZELTME (2026-12-08, Reis talebi -- "delta isaret yerine
            # yazi ile artan/azalan gibi bir sey"): sadece renkli +/-
            # rakam yerine "Artıyor"/"Azalıyor" kelimesi + rakam birlikte
            # gosteriliyor (Net icin de aynisi).
            def _fmt_delta(v):
                if v is None:
                    return '<span style="color:#666;">—</span>'
                if v > 0:
                    return f'<span style="color:#00E676;">Artıyor {v:+,}</span>'
                if v < 0:
                    return f'<span style="color:#FF3B3B;">Azalıyor {v:+,}</span>'
                return '<span style="color:#999;">Değişmedi</span>'

            def _fmt_ratio(v, suffix=""):
                if v is None:
                    return '<span style="color:#666;">—</span>'
                return f'<span style="color:#DDDDDD;">{v:+.2f}{suffix}</span>'

            # EKLENDI (2026-12-16, Reis talebi -- "Net/OI ve Spread/|Net|
            # satirlarini sade, hizli karar verdirir hale getir"): format
            # degisikligi (Net/OI -> yuzde, Spread/|Net| -> çarpan/x) +
            # her iki satirin altina ince, tek-bar gosterge. Esikler
            # UYDURULMADI -- Reis'in kendi COT modulu spesifikasyonunda
            # (ayni gun) zaten yazili olan bantlar kullanildi: Net/OI
            # icin |%5| "dusuk/notr" sinirini "Ince Net" tanimi icin, %20
            # "uc/kalabalik" sinirinin biraz ustunu (%30) bar'in gorsel
            # olcek sinirini icin aldik (bar sinirsiz patlamiyor, sadece
            # oraya kadar doluyor -- deger daha buyukse bar ucta kalir,
            # sayisal deger degismez).
            def _fmt_net_oi_pct(v):
                if v is None:
                    return '<span style="color:#666;">—</span>'
                color = "#00E676" if v > 0 else ("#FF3B3B" if v < 0 else "#999")
                return f'<span style="color:{color};font-weight:700;">{v * 100:+.1f}%</span>'

            def _fmt_spread_net_x(v):
                if v is None:
                    return '<span style="color:#666;">—</span>'
                return f'<span style="color:#DDDDDD;font-weight:700;">{v:.1f}x</span>'

            _NET_OI_BAR_MAX = 0.30  # ±%30 gorsel olcek siniri (esik degil, sadece bar genisligi)
            _SPREAD_NET_BAR_MAX = 10.0  # 0-10x gorsel olcek siniri
            _INCE_NET_EsIK = 0.05  # Reis'in kendi spesinde Net/OI icin "dusuk/notr" siniri

            def _bar_net_oi(cat):
                v = cat_data[cat]["net_over_oi"]
                if v is None:
                    return '<div style="height:5px;"></div>'
                _clamped = max(-_NET_OI_BAR_MAX, min(_NET_OI_BAR_MAX, v))
                _pos = 50 + (_clamped / _NET_OI_BAR_MAX) * 50
                _color = "#00E676" if v > 0 else ("#FF3B3B" if v < 0 else "#999")
                return (
                    '<div style="position:relative;height:5px;background:#222;border-radius:2px;margin:1px 2px;">'
                    '<div style="position:absolute;left:50%;top:-1px;width:1px;height:7px;background:#555;"></div>'
                    f'<div style="position:absolute;left:{_pos:.1f}%;top:-2px;width:3px;height:9px;'
                    f'background:{_color};border-radius:1px;transform:translateX(-50%);"></div>'
                    '</div>'
                )

            def _bar_spread_net(cat):
                _noi = cat_data[cat]["net_over_oi"]
                _son = cat_data[cat]["spread_over_net"]
                if _noi is not None and abs(_noi) < _INCE_NET_EsIK:
                    # FAZ_C_11_INCE_NET_HIZALAMA_V1 (Reis talebi, Faz C madde 11): ESKIDEN
                    # bu sadece duz bir <span> donuyordu -- normal bar
                    # satirinin ("_bar_spread_net"in alt kismi) sabit
                    # height:5px'li <div>'inden FARKLI bir kutu yuksekligine
                    # sahipti, bu da ozellikle Producer/Merchant gibi ayni
                    # satirda baska kategorilerin HALA normal bar gosterdigi
                    # durumlarda satirin gorsel olarak KAYMASINA sebep
                    # oluyordu. YENI bir deger/esik UYDURULMADI -- SADECE
                    # kutu AYNI height:5px/margin ile sarilip flex ile
                    # ortalandi (metin tasip gorunur kalmaya devam eder,
                    # overflow:visible), boylece hucrenin KENDI dikey
                    # alani diger bar hucreleriyle AYNI kaliyor.
                    return (
                        '<div style="position:relative;height:5px;margin:1px 2px;'
                        'display:flex;align-items:center;justify-content:center;overflow:visible;">'
                        '<span style="color:#FFC107;font-size:11px;white-space:nowrap;">İnce Net</span>'
                        '</div>'
                    )
                if _son is None:
                    return '<div style="height:5px;"></div>'
                _fill = max(0.0, min(1.0, abs(_son) / _SPREAD_NET_BAR_MAX)) * 100
                return (
                    '<div style="position:relative;height:5px;background:#222;border-radius:2px;margin:1px 2px;">'
                    f'<div style="position:absolute;left:0;top:0;width:{_fill:.1f}%;height:100%;'
                    'background:#30D5C8;border-radius:2px;"></div>'
                    '</div>'
                )

            # DUZELTME (2026-12-08, Reis talebi -- tablo TRANSPOZE):
            # ESKIDEN kategoriler satir, metrikler sutundu (11 sutun ->
            # yatay scroll gerekiyordu). SIMDI kategoriler UST SUTUN
            # basligi (yan yana, sari renk), metrikler SOLDAN satir
            # basligi (Long/Short/Net/.., parlak beyaz + buyuk font) --
            # sadece 6 sutun (metrik adi + 5 kategori) oldugu icin scroll
            # gerekmiyor. Ayni veri/mantik, sadece yon degisti.
            cat_data = {}
            for cat in cat_order:
                c = categories.get(cat) or {}
                long_v = c.get("long", 0) or 0
                short_v = c.get("short", 0) or 0
                net_v = c.get("net")
                if net_v is None:
                    net_v = long_v - short_v

                spread_v = c.get("spread")
                spread_txt = f'{spread_v:,.0f}' if isinstance(spread_v, (int, float)) else None

                spread_over_net = None
                if isinstance(spread_v, (int, float)) and net_v:
                    spread_over_net = spread_v / abs(net_v)
                net_over_oi = None
                if isinstance(oi, (int, float)) and oi:
                    net_over_oi = net_v / oi

                tl, ts, tsp = c.get("traders_long"), c.get("traders_short"), c.get("traders_spread")
                trader_parts = [
                    str(int(tl)) if isinstance(tl, (int, float)) else "—",
                    str(int(ts)) if isinstance(ts, (int, float)) else "—",
                    str(int(tsp)) if isinstance(tsp, (int, float)) else "—",
                ]
                trader_txt = "/".join(trader_parts)

                cat_data[cat] = {
                    "long": long_v, "short": short_v, "net": net_v,
                    "d_long": _long_chg.get(cat), "d_short": _short_chg.get(cat), "d_net": _net_chg.get(cat),
                    "spread": spread_txt, "spread_over_net": spread_over_net, "net_over_oi": net_over_oi,
                    "trader": trader_txt,
                }

            def _cell_long(cat):
                return f'<span style="color:#00E676;">{cat_data[cat]["long"]:,}</span>'

            def _cell_short(cat):
                return f'<span style="color:#FF3B3B;">{cat_data[cat]["short"]:,}</span>'

            def _cell_net(cat):
                nv = cat_data[cat]["net"]
                color = "#00E676" if nv > 0 else ("#FF3B3B" if nv < 0 else "#999")
                return f'<span style="color:{color};font-weight:700;">{nv:+,}</span>'

            def _cell_spread(cat):
                v = cat_data[cat]["spread"]
                return f'<span style="color:#DDDDDD;">{v}</span>' if v is not None else '<span style="color:#666;">—</span>'

            def _cell_trader(cat):
                return f'<span style="color:#999;">{cat_data[cat]["trader"]}</span>'

            metric_rows = [
                ("Long", _cell_long),
                ("Short", _cell_short),
                ("Net", _cell_net),
                ("Δ Long", lambda cat: _fmt_delta(cat_data[cat]["d_long"])),
                ("Δ Short", lambda cat: _fmt_delta(cat_data[cat]["d_short"])),
                ("Δ Net", lambda cat: _fmt_delta(cat_data[cat]["d_net"])),
                ("Spread", _cell_spread),
                ("Spread/|Net|", lambda cat: _fmt_spread_net_x(cat_data[cat]["spread_over_net"])),
                ("__bar_spread_net__", _bar_spread_net),
                ("Net/OI", lambda cat: _fmt_net_oi_pct(cat_data[cat]["net_over_oi"])),
                ("__bar_net_oi__", _bar_net_oi),
                ("Trader L/S/Sp", _cell_trader),
            ]

            # EKLENDI (2026-12-16): satir basligi yaninda kisa not/tooltip
            # (native HTML title= -- uzerine gelince gorunur, ekstra yer
            # kaplamaz). Sadece Reis'in belirttigi 2 satir icin.
            _row_notes = {
                "Net/OI": "0'a yakınsa net yoğunluk hafif, uçlarda kalabalık/sıkışma riski artar.",
                "Spread/|Net|": "Yüksekse net yön ince/spread ağırlıklı (süpürme zemini); düşükse net yön daha baskın.",
            }

            header_cells = "".join(
                f'<th style="padding:7px 8px;text-align:center;color:#FFC107;font-size:14px;font-weight:700;">{cat_labels.get(cat, cat)}</th>'
                for cat in cat_order
            )

            body_rows_html = []
            for label, fn in metric_rows:
                # "__bar_...__" ile baslayan satirlar ince gosterge barlaridir --
                # etiket sutununda bos kalir, ustteki metrik satirina gorsel
                # olarak yapismis gibi dursun diye dikey padding/line-height
                # dusuruldu.
                _is_bar_row = label.startswith("__bar_")
                if _is_bar_row:
                    value_cells = "".join(
                        f'<td style="padding:0 8px 6px 8px;text-align:center;">{fn(cat)}</td>'
                        for cat in cat_order
                    )
                    body_rows_html.append(f'<tr><td style="padding:0 8px;"></td>{value_cells}</tr>')
                    continue

                value_cells = "".join(
                    f'<td style="padding:7px 8px;text-align:center;font-size:14px;">{fn(cat)}</td>'
                    for cat in cat_order
                )
                _note = _row_notes.get(label)
                _title_attr = f' title="{_note}"' if _note else ""
                _hint = ' <span style="color:#555;font-size:11px;">ⓘ</span>' if _note else ""
                body_rows_html.append(
                    f'<tr>'
                    f'<td{_title_attr} style="padding:7px 8px;color:#FFFFFF;font-weight:700;font-size:15px;cursor:{"help" if _note else "default"};">{label}{_hint}</td>'
                    f'{value_cells}'
                    f'</tr>'
                )

            table_html = f'''
            <div style="background:#0a0a0a;border:1px solid #1E4FA8;border-radius:4px;padding:8px;margin:8px 0;overflow-x:auto;">
              <table style="width:100%;border-collapse:collapse;font-size:14px;table-layout:fixed;">
                <colgroup>
                  <col style="width:17%;">
                  <col style="width:16.6%;">
                  <col style="width:16.6%;">
                  <col style="width:16.6%;">
                  <col style="width:16.6%;">
                  <col style="width:16.6%;">
                </colgroup>
                <thead>
                  <tr style="background:#111;">
                    <th style="padding:7px 8px;text-align:left;color:#00E5FF;font-size:14px;">Metrik</th>
                    {header_cells}
                  </tr>
                </thead>
                <tbody>
                  {''.join(body_rows_html)}
                </tbody>
              </table>
            </div>
            '''
            components.html(table_html, height=460, scrolling=False)

            # EKLENDI (2026-12-08, Reis talebi -- "kurumsal ayrisma
            # ozeti"): Asset Manager vs Leveraged Funds (TFF) veya
            # Managed Money vs Producer/Merchant+Swap Dealer (DIS) net
            # yonlerinin uyumlu mu zit mi oldugu, tek satirlik ozet.
            from sources.cot_interpreter import interpret_institutional_divergence
            _div = interpret_institutional_divergence(categories, report_type=report_type)
            _DIR_TR = {"L": "Long", "S": "Short", "F": "Nötr"}
            if _div["status"] == "UYUMLU":
                st.caption(
                    f"🤝 Kurumsal Uyum: {_div['group_a_name']} ({_DIR_TR[_div['dir_a']]}) "
                    f"ve {_div['group_b_name']} ({_DIR_TR[_div['dir_b']]}) aynı yönde."
                )
            elif _div["status"] == "ZITLASMA":
                st.caption(
                    f"⚡ Kurumsal Zıtlaşma: {_div['group_a_name']} ({_DIR_TR[_div['dir_a']]}) "
                    f"ile {_div['group_b_name']} ({_DIR_TR[_div['dir_b']]}) ters yönde."
                )
            else:
                st.caption(
                    f"⚪ Kurumsal Ayrışma: {_div['group_a_name']} veya {_div['group_b_name']} nötr/veri yetersiz."
                )

            st.metric("Açık Pozisyon (OI)", f"{oi:,}" if isinstance(oi, (int, float)) else str(oi))
            st.caption("⚠️ COT doğrudan CTA pozisyonu değildir. Non-Reportable ters indikatör olarak değerlendirilir.")

            # EKLENDI (2026-12-16, Reis talebi -- "Yapisal COT, Konsantrasyon
            # ve Akis Analitigi Modulu", gorev tanimi: 01ebd035-attachment.txt):
            # mevcut COT RAPORU DEGISTIRILMEDEN, ek bir alt bolum. Tum hesap
            # mantigi sources/cot_structural.py'de (UI'dan bagimsiz, ayrica
            # test edilebilir) -- burada sadece cagrilip gosteriliyor.
            # Fail-closed: tum blok try/except icinde, bir hata olursa SADECE
            # bu bolum "Veri Yok" benzeri bir uyari gosterir, sayfanin geri
            # kalani ETKILENMEZ.
            st.markdown("---")
            st.markdown("##### 🧩 Ek Yapısal COT & Akış Bölümü")
            try:
                from sources.cot_structural import compute_structural_section

                _prev_cot = next(
                    (c for c in cot_records[1:] if c.get("metadata", {}).get("categories")),
                    None,
                )
                _prev_categories = (
                    _prev_cot.get("metadata", {}).get("categories") if _prev_cot else None
                )
                _traders_total = metadata.get("traders_total")

                # EKLENDI (2026-12-16, Reis talebi -- "eksik kalanlari da
                # yapalim"): Post-Cutoff Delta OI icin gunluk OI koprusu
                # (sources/cme_oi_loader.py, merkez_cme_oi -> ayni
                # merkez_data volume, GEX ile birebir ayni yontem). Fail-
                # closed: dosya/tarih yoksa None -> metrik UNKNOWN doner,
                # uydurulmaz.
                from sources.cme_oi_loader import (
                    get_oi_on_date, get_latest_oi, is_rollover_in_progress, get_term_structure,
                )

                _cutoff_oi = get_oi_on_date(selected_product, report_date)
                _latest_oi_row = get_latest_oi(selected_product)
                _latest_daily_oi = _latest_oi_row.get("oi") if _latest_oi_row else None
                # EKLENDI (2026-12-16, Reis talebi -- "otomatik olmali, ben
                # aklimda tutamam"): roll tespiti cme_oi_loader.py'deki
                # GERCEK term_structure karsilastirmasiyla (next_oi >=
                # front_oi) yapiliyor, hicbir tarih/esik UYDURULMADI.
                _rollover = is_rollover_in_progress(selected_product)
                _ts = get_term_structure(selected_product)
                # EKLENDI (2026-12-16, Reis talebi -- "eksik kalanlari da
                # yapalim", Top4/Top8): MERKEZ artik bu alani export ediyor
                # (cftc_adapter.py patch'i), metadata'dan dogrudan okunuyor.
                _concentration = metadata.get("concentration")

                # EKLENDI (2026-12-17, Reis talebi -- "OI-vs-Fiyat (Sali-
                # Sali) Matrisi" icin KOK SEBEP cozumu, "en saglalikisi
                # nasilsa oyle yap" onayi): merkez_historical_daily
                # koprusu (sources/historical_daily_loader.py, GEX/OI ile
                # AYNI yontem). "Guncel fiyat" icin sayfanin KENDI zaten
                # kullandigi get_price_data() (bkz. yukaridaki watchlist
                # bolumu) -- YENI bir "guncel fiyat" tanimi UYDURULMADI.
                # "Sali kesinti fiyati" icin SADECE tam tarih esleyen
                # kayit kullanilir (yuvarlama yok, cme_oi_loader.py'deki
                # AYNI disiplin). Ikisinden biri eksikse delta_price None
                # kalir -> metric_oi_price_matrix zaten UNKNOWN doner,
                # uydurulmaz.
                from sources.historical_daily_loader import get_close_on_date

                _current_price = (get_price_data(selected_product) or {}).get("last")
                _cutoff_price = get_close_on_date(selected_product, report_date)
                _delta_price = (
                    _current_price - _cutoff_price
                    if (_current_price is not None and _cutoff_price is not None)
                    else None
                )

                _struct = compute_structural_section(
                    selected_product,
                    report_type,
                    categories,
                    oi,
                    traders_total=_traders_total,
                    prev_categories=_prev_categories,
                    cutoff_oi=_cutoff_oi,
                    latest_daily_oi=_latest_daily_oi,
                    delta_price=_delta_price,
                    rollover_in_progress=_rollover,
                    concentration=_concentration,
                )

                _net_oi = _struct["net_oi"]
                _spread_net = _struct["spread_net"]
                _avg = _struct["avg_contracts"]
                _overlap = _struct["overlap"]
                _cot_idx = _struct["cot_index"]
                _nonrep = _struct["nonreportable"]
                _phys = _struct["physical_units"]

                _c1, _c2, _c3 = st.columns(3)
                with _c1:
                    st.metric(
                        "Net/OI (%)",
                        f"{_net_oi['pct']*100:+.1f}%" if _net_oi.get("pct") is not None else "Veri Yok",
                        help="<%5 düşük/nötr · %5-%20 orta · ≥%20 uç/kalabalık",
                    )
                with _c2:
                    st.metric(
                        "Spread/|Net| (x)",
                        f"{_spread_net['x']:.1f}x" if _spread_net.get("x") is not None else "Veri Yok",
                        help="<1.5x düşük · 1.5-5.0x orta · >5.0x yüksek",
                    )
                with _c3:
                    st.metric(
                        "Overlap Index (x)",
                        f"{_overlap['value']:.2f}x" if _overlap.get("value") is not None else "Veri Yok",
                        help="<1.15x düşük · 1.15-1.40x orta · >1.40x yüksek (traders_total gerektirir)",
                    )

                _c4, _c5, _c6 = st.columns(3)
                with _c4:
                    st.metric(
                        "Long Avg (kontrat/trader)",
                        f"{_avg['long_avg']:,.0f}" if _avg.get("long_avg") is not None else "Veri Yok",
                    )
                with _c5:
                    st.metric(
                        "Short Avg (kontrat/trader)",
                        f"{_avg['short_avg']:,.0f}" if _avg.get("short_avg") is not None else "Veri Yok",
                    )
                with _c6:
                    if _cot_idx.get("value") is not None:
                        st.metric(
                            f"COT Index ({_cot_idx.get('weeks_available')} hafta)",
                            f"%{_cot_idx['value']:.0f}",
                            help="≤%15 alt uç/tükenme · %15-%85 orta bant · ≥%85 üst uç/doygunluk. "
                                 "Pencere şu an kısıtlı — evidence.db zamanla biriktikçe daha anlamlı hale gelir.",
                        )
                    else:
                        st.metric("COT Index", "Veri Yok")

                if _avg.get("delta_note"):
                    _DELTA_NOTE_TR = {
                        "BUYUK_OYUNCU_KONSANTRASYONU": "📌 Büyük oyuncu konsantrasyonu: kontrat hacmi arttı, trader sayısı artmadı.",
                        "KATILIM_GENISLEMESI": "📈 Katılım genişlemesi: hem kontrat hem trader sayısı arttı.",
                        "TASFIYE_COZULME": "📉 Tasfiye/çözülme: hem kontrat hem trader sayısı azaldı.",
                        "KUCUK_OYUNCU_GIRISI_BUYUK_OYUNCU_CIKISI": "🔀 Küçük oyuncu girişi / büyük oyuncu çıkışı.",
                    }
                    st.caption(_DELTA_NOTE_TR.get(_avg["delta_note"], _avg["delta_note"]))

                if _nonrep.get("pct") is not None:
                    st.caption(
                        f"👤 Nonreportable (küçük oyuncu) Net/OI: {_nonrep['pct']*100:+.1f}% "
                        f"({_nonrep['band'].replace('_', ' ').title()}) — ters (contrarian) filtre olarak değerlendirilir."
                    )

                if _phys:
                    st.caption(
                        f"🛢️ Fiziksel birim: Long taraf ≈ {_phys['total']:,.0f} {_phys['unit']} "
                        f"(kontrat başı {_phys['contract_size']:,} {_phys['unit']})"
                    )

                # EKLENDI (2026-12-16, Reis talebi -- "eksik kalanlari da
                # yapalim"): gunluk OI koprusu kuruldu (sources/
                # cme_oi_loader.py) -- bu urun icin hem Sali kesinti hem de
                # en son gunluk OI varsa goster, yoksa (urun bu kapsamda
                # degilse/retention disindaysa) acikca "Veri Yok" de.
                _post_cutoff = _struct["post_cutoff_oi"]
                if _post_cutoff.get("pct") is not None:
                    if _post_cutoff.get("band") == "ROLLOVER":
                        _ts_txt = ""
                        if _ts and _ts.get("front_oi") is not None and _ts.get("next_oi") is not None:
                            _ts_txt = (
                                f" (ön vade {_ts['front_expiry']}: OI {_ts['front_oi']:,.0f} · "
                                f"sonraki vade {_ts['next_expiry']}: OI {_ts['next_oi']:,.0f})"
                            )
                        st.caption(
                            f"🔄 Post-Cutoff Δ OI: {_post_cutoff['pct']:+.1f}% — ancak bu değişim "
                            f"**vade geçişinden (roll)** kaynaklanıyor, pozisyon kapanışı değil"
                            f"{_ts_txt} → Kör Nokta Uyarısı bilerek bastırıldı."
                        )
                    else:
                        _pc_renk = "🟠" if _post_cutoff.get("band") == "KOR_NOKTA_UYARISI" else "ℹ️"
                        st.caption(
                            f"{_pc_renk} Post-Cutoff Δ OI: Sali kesintisinden bu yana OI "
                            f"{_post_cutoff['pct']:+.1f}% değişti "
                            f"({'Kör Nokta/Güncellik Uyarısı' if _post_cutoff.get('band') == 'KOR_NOKTA_UYARISI' else 'normal'})."
                        )
                else:
                    st.caption("ℹ️ Post-Cutoff Δ OI: bu ürün için günlük OI verisi yok → Veri Yok.")

                # EKLENDI (2026-12-17, bu oturumda fark edildi -- delta_price
                # hesaplaniyor ve metric_oi_price_matrix() calisiyordu ama
                # UI'da bunu GOSTEREN bir satir hic yazilmamisti; sadece
                # generate_sonuc() icinde 4. oncelik ("Taze Yonlu Akis") olarak
                # DOLAYLI kullaniliyordu, TAZE_ALIM/TAZE_SATIM disindaki
                # KISA_KAPAMA/UZUN_TASFIYE durumlari hic gorunmuyordu. Yeni bir
                # yorum/esik UYDURULMADI -- sadece metric_oi_price_matrix()'in
                # zaten dondurdugu 4 kutu etiketi (Reis'in gorev tanimindaki
                # isimler) dogrudan gosteriliyor.
                _oi_px = _struct["oi_price_matrix"]
                _OI_PX_ETIKET = {
                    "TAZE_ALIM": "Taze Alım (OI↑ + Fiyat↑)",
                    "KISA_KAPAMA": "Kısa Kapama (OI↓ + Fiyat↑)",
                    "TAZE_SATIM": "Taze Satım (OI↑ + Fiyat↓)",
                    "UZUN_TASFIYE": "Uzun Tasfiye (OI↓ + Fiyat↓)",
                }
                _oi_px_case = _oi_px.get("case")
                if _oi_px_case in _OI_PX_ETIKET:
                    st.caption(f"📐 OI-Fiyat (Salı-Salı) Matrisi: {_OI_PX_ETIKET[_oi_px_case]}.")
                else:
                    st.caption("ℹ️ OI-Fiyat (Salı-Salı) Matrisi: bu ürün için kesinti fiyatı/güncel fiyat eksik → Veri Yok.")

                # EKLENDI (2026-12-16, Reis talebi -- "eksik kalanlari da
                # yapalim"): Top4/Top8 artik hesaplanabiliyor (MERKEZ'in
                # cftc_adapter.py'sine eklenen conc_* alanlari). Esik/yorum
                # eklenmedi (spesifikasyonda bu katman icin sayisal bir esik
                # verilmedi) -- ham yuzdeler gosteriliyor.
                _topc = _struct["top_concentration"]
                if _topc.get("band") == "OK":
                    def _pc(v):
                        return f"{v:.1f}%" if v is not None else "Veri Yok"
                    st.caption(
                        f"🔝 Top4/Top8 Yoğunlaşma (Gross): "
                        f"L {_pc(_topc['top4_gross_long'])} / {_pc(_topc['top8_gross_long'])} · "
                        f"S {_pc(_topc['top4_gross_short'])} / {_pc(_topc['top8_gross_short'])}"
                    )
                    st.caption(
                        f"🔝 Top4/Top8 Yoğunlaşma (Net): "
                        f"L {_pc(_topc['top4_net_long'])} / {_pc(_topc['top8_net_long'])} · "
                        f"S {_pc(_topc['top4_net_short'])} / {_pc(_topc['top8_net_short'])}"
                    )
                else:
                    st.caption("ℹ️ Top4/Top8 Yoğunlaşma Oranları: bu ürün için veri yok → Veri Yok.")

                _sonuc = _struct["sonuc"]
                _SONUC_RENK = {
                    "VERI_YOK": "#999999",
                    "KOR_NOKTA": "#FF9800",
                    "DOYGUNLUK": "#F44336",
                    "TUKENME": "#F44336",
                    "TAZE_AKIS": "#4CAF50",
                    "SUPURME_BOLGESI": "#FFC107",
                    "KONSANTRASYON": "#2196F3",
                    "NOTR": "#9E9E9E",
                }
                _renk = _SONUC_RENK.get(_sonuc["code"], "#9E9E9E")
                # DUZELTME (2026-12-16, Reis talebi -- "somut sonuc bolumu
                # silik olmus"): metin rengi ESKIDEN tanimsizdi, Streamlit'in
                # varsayilan sonuc (muted/secondary) rengini miras aliyordu
                # ve koyu arka planda OKUNMUYORDU. Yeni bir renk sistemi
                # UYDURULMADI -- sadece zaten var olan _renk (kutunun kendi
                # rengi) ETIKET icin, metin icin standart yuksek-kontrast
                # beyaz/acik gri (#F0F0F0) acikca tanimlandi.
                st.markdown(
                    f'<div style="border-left:4px solid {_renk}; padding:10px 14px; '
                    f'background:rgba(255,255,255,0.07); border-radius:4px; margin-top:8px;">'
                    f'<span style="color:{_renk}; font-weight:700;">🎯 Somut Sonuç &amp; Uyarı:</span>'
                    f'<br><span style="color:#F0F0F0;">{_html.escape(_sonuc["text"])}</span>'
                    f'</div>',
                    unsafe_allow_html=True,
                )
            except Exception as _struct_err:
                st.caption(f"⚠️ Yapısal COT bölümü hesaplanamadı: {_struct_err}")

        # DUZELTME (2026-12-08, 18. tur, Reis talebi): bu uyari/bilgi
        # metinleri KARAR MOTORU'nun metrik kutularinin hemen altindan
        # alinip COT RAPORU'nun en altina tasindi -- COT/spread ile ilgili
        # oldugu icin orada daha anlamli.
        # DUZELTME (2026-12-12): KARAR MOTORU artik ayri bir st.fragment
        # icinde oldugu icin (yukarida), '_is_conflict' gibi degiskenler
        # artik buradan GORULEMEZ -- fragment onlari session_state'e
        # ("_cta_karar_ctx") yaziyor, burada OKUNUYOR. Urun degismisse veya
        # fragment hic basarili calismamissa (ctx'teki product uyusmuyorsa)
        # sessizce atlaniyor -- eski 'locals()' kontrolunun AYNI amaci.
        _kctx = st.session_state.get("_cta_karar_ctx") or {}
        if _kctx.get("product") == selected_product:
            _sig = _kctx["sig"]
            _extremity = _kctx["extremity"]
            _cot_spread_info = _sig.get("cot_spread_info") or {}
            _is_conflict = _sig.get("is_conflict", False)
            _conflict_src = _sig.get("conflict_sources", [])
            _trend_div = _sig.get("trend_divergence", "NONE")
            _trend_persist = _sig.get("trend_persistence", 0)
            _skor = _sig.get("final_score", 0)
            _signal_type = _sig.get("signal_type", "mixed")
            if _extremity.get("status") == "OK":
                st.caption(f"Ekstremite: %{_extremity['extremity_level']:.0f} "
                           f"(son {_extremity['weeks_available']} hafta)")
            else:
                st.caption(f"⏳ Ekstremite oluşuyor ({_extremity.get('weeks_available', 0)}/4 hafta)")
            if _cot_spread_info.get("score_source") == "SPREAD_NET_OI":
                st.caption("🧭 Kaynak: Spread/Net-OI göstergesi")
            elif _cot_spread_info.get("score_source") == "LEGACY_NET_OI":
                st.caption("ℹ️ Kaynak: Klasik Net/OI (spread verisi eksik)")

            if _is_conflict:
                st.warning(f"⚠️ ÇELİŞKİLİ SİNYAL — {' + '.join(_conflict_src)} ters yönde")

            if _trend_div == "HARD":
                st.error("⛔ FİYAT TRENDİYLE TAM ÇELİŞKİ — pozisyonlama/sentiment ters yönde ama fiyat "
                         f"{_trend_persist} periyottur güçlü şekilde tersine gidiyor. Sinyal BEKLE'ye zorlandı.")
            elif _trend_div == "SOFT":
                st.warning(f"⚠️ Fiyat trendi sinyalin tersine ({_trend_persist} periyottur) — "
                           "\"GÜÇLÜ\" etiketi bu yüzden bastırıldı, normal AL/SAT'a düşürüldü.")
            elif _trend_div == "WEAK":
                st.caption("ℹ️ Fiyat trendi sinyalin tersine ama henüz kısa/zayıf — izlemeye değer.")

            # YENI (2026-10-28): misterpuertas (CTA Flow) + juanjesusmontoy (SPX Gamma)
            _cta_flow_s = _sig.get("cta_flow_score")
            _gamma_regime = _sig.get("gamma_regime")
            _gamma_levels = _sig.get("gamma_levels")
            if _cta_flow_s is not None:
                st.caption(f"📊 misterpuertas CTA Flow (1W baz senaryo): {_cta_flow_s:+.3f} (skora harmanlandı)")
            if _gamma_regime:
                _gcolor = "🔴" if _gamma_regime == "negative" else "🟢"
                _gtxt = "NEGATİF (kırılgan/oynak)" if _gamma_regime == "negative" else "POZİTİF (stabilize edici)"
                st.caption(f"{_gcolor} JJ Montoya — SPX Gamma Rejimi: {_gtxt} | Güven çarpanı: "
                           f"×{_sig.get('gamma_confidence_mult', 1.0):.2f}")
                if _gamma_levels:
                    st.caption(f"   Put Wall {_gamma_levels.get('put_wall')} | "
                               f"Gamma Flip {_gamma_levels.get('gamma_flip')} | "
                               f"Call Wall {_gamma_levels.get('call_wall')}")
                # JJ_MONTOYA_KAYNAK_NOTU_V1: yukaridaki "📞 Call Wall / 📱 Put Wall" paneli
                # (merkez_cme_gex -- kurumsal, hesaplanmis GEX verisi) ile
                # karismasin diye -- JJ Montoya paneli juanjesusmontoy'un
                # HAFTALIK TWEET'INDEN scrape edilen KISISEL bir yorumdur,
                # kurumsal/hesaplanmis bir veri degildir. Hesap/mantik
                # DEGISMEDI, sadece kaynak netligi icin kisa not eklendi.
                st.caption("   ⚠️ (bireysel görüş / scrape, kurumsal GEX değil)")

            st.caption(f"Skor: {_skor:+.4f} | Sinyal Tipi: {_signal_type}")
            # FAZ_2A_KAPSAM_GENISLETME_V1 (Reis onayli): oncesinde burada
            # "Faz 2A kapsami disinda" dipnotu vardi -- ama Karar Motoru,
            # Spread/Net-OI ve Ek Yapisal COT & Akis Bolumu zaten TUM urunler
            # icin calisiyordu (MAJOR_PRODUCTS hicbir hesaplamayi KISITLAMIYORDU,
            # sadece bu dipnotu yazdiriyordu) -- yaniltici oldugu icin kaldirildi.


        st.divider()
        with st.expander("📋 İZLEME LİSTESİNDE OLMAYAN ÜRÜNLER", expanded=False):
            offlist = offlist_products()
            offlist = {k: v for k, v in offlist.items() if k.upper() not in EGZOTIK and k.upper() not in COT_ALIASES}

            if not offlist:
                st.caption(f"Şu an {len(TRACKED_CODES)} ürün dışında konuşulan bir varlık yok.")
            else:
                groups = {"ABD_ENDEKS": [], "ABD_ETF": [], "EMTIA": [], "ABD_HISSE": [], "ASYA": []}
                for sembol, data in sorted(offlist.items()):
                    grp = categorize_offlist(sembol)
                    groups[grp].append((sembol, data))

                GROUP_TITLES = {
                    "ABD_ENDEKS": "🇺🇸 ABD ENDEKSLERİ",
                    "ABD_ETF": "📊 ABD ETF'LERİ",
                    "EMTIA": "🛢️ EMTİA / KRİPTO / FOREX",
                    "ABD_HISSE": "💼 ABD HİSSELERİ",
                    "ASYA": "🇭🇰 ASYA / HK",
                }

                for grp_key in ["ABD_ENDEKS", "ABD_ETF", "EMTIA", "ABD_HISSE", "ASYA"]:
                    items = groups[grp_key]
                    if not items:
                        continue
                    st.markdown(f"**{GROUP_TITLES[grp_key]}** ({len(items)})")
                    for sembol, data in items:
                        isim = data.get("isim", "") or ""
                        yonler = ", ".join(sorted(data["yonler"])) if data["yonler"] else "—"
                        kaynaklar = ", ".join(sorted(data["kaynaklar"])) if data["kaynaklar"] else "—"
                        st.markdown(
                            f'<div style="background:#0a0a0a;border:1px solid #333;border-radius:4px;padding:6px 10px;margin:4px 0;">'
                            f'<div style="color:#FFC107;font-size:14px;font-weight:800;">{sembol} — {isim}</div>'
                            f'<div style="color:#B8D4FF;font-size:12px;margin-top:3px;">Yön: {yonler}</div>'
                            f'<div style="color:#888;font-size:11px;margin-top:2px;">Kaynak: {kaynaklar}</div>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )



# ============================================================
# SEKME 2 — X ANALİZLERİ
# ============================================================
with tab_x:
    st.markdown(f"### 📱 X ANALİZLERİ")
    st.caption(f"Varlık içeren: {x_analyzed} / Toplam: {x_total} analiz")

    if not x_with_assets:
        st.warning("Henüz varlık içeren X analizi yok.")
    else:
        for item in x_with_assets[-50:][::-1]:
            username = item.get("username", "")
            text = item.get("text", "")
            ozet = item.get("ozet", "")
            varliklar = item.get("varliklar", [])
            analyzed_at = item.get("analyzed_at", "")[:16]

            with st.expander(f"@{username} — {text[:80]}...", expanded=False):
                st.markdown(f"**@{username}** — *{analyzed_at}*")
                st.write(text)

                if ozet and not ozet.startswith("Hata"):
                    st.markdown(
                        f'<div style="background:#0F2A5C;padding:10px 12px;border-radius:6px;margin:6px 0;border-left:4px solid #00E5FF;">'
                        f'<div style="color:#00E5FF;font-size:13px;font-weight:800;margin-bottom:4px;">📝 ÖZET</div>'
                        f'<div style="color:#FFF;font-size:14px;font-weight:700;line-height:1.5;">{ozet}</div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )

                for v in varliklar:
                    sembol = v.get("sembol", "?")
                    isim = v.get("isim", "")
                    vyon = v.get("yon", "NÖTR")
                    skor = v.get("skor", 0.5)
                    gerekce = v.get("gerekce", "")
                    bar = make_bar_html(vyon, skor)
                    st.markdown(
                        f'<div style="background:#0a0a0a;border:1px solid #1E4FA8;border-radius:4px;padding:6px 10px;margin:4px 0;">'
                        f'<div style="color:#00E5FF;font-size:14px;font-weight:800;margin-bottom:3px;">{sembol} — {isim}</div>'
                        f'{bar}'
                        f'<div style="color:#CCC;font-size:12px;margin-top:3px;line-height:1.4;">{gerekce}</div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )

st.divider()
st.caption("CTA ERHAN Terminali | Kanıt Öncelikli | Salt Okunur İstihbarat")