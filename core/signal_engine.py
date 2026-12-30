"""
CTA ERHAN KARAR MOTORU — Signal Engine
=======================================
Faz 2A sinyal uretim motoru.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

from core.signals_db import global_signals_db
from sources.trend_loader import get_trend_data
from sources.cot_extremity import get_cot_extremity


# ============================================================
# SABITLER (HIPOTEZ — backtest ile kalibre edilecek)
# ============================================================

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
DATA_DIR = PROJECT_ROOT / "data"
SNAPSHOTS_DIR = DATA_DIR / "snapshots"

# DUZELTME (2026-10-28, Reis'in "ZS GUCLU AL diyor ama fiyat gunlerdir
# dusuyor" raporu sonrasi, KAPSAMLI ELDEN GECIRME): bu motor onceden SADECE
# pozisyonlama (COT) + haber sentimenti (Radar) + makale sentimenti
# (Tickmill) kullaniyordu. UCUNDE DE gercek fiyat hareketine bakan tek bir
# bit yoktu. Artik CTA Terminal'in (C:\cta_terminal) zaten canli urettigi,
# gercek fiyattan hesaplanmis EWMAC trend verisi (sources/trend_loader.py)
# 4. bilesen olarak ekleniyor. TREND'in payi bilerek COT ile esit/yakin
# tutuldu -- cunku COT gecmise donuk bir pozisyon fotografi, TREND ise
# "fiyat SU AN ne yapiyor" sorusunun dogrudan cevabi; ikisi de onemli,
# biri digerini bastirmamali.
WEIGHTS_DEFAULT = {"COT": 0.35, "Radar": 0.25, "Tickmill": 0.10, "Trend": 0.30}
WEIGHTS_COT_FRESH = {"COT": 0.40, "Radar": 0.20, "Tickmill": 0.10, "Trend": 0.30}
# TREND verisi o an bayat/yoksa (CTA Terminal calismiyorsa), payi orantili
# olarak digerlerine geri dagitiyoruz -- sistem TREND'siz de calismaya
# devam etsin (eski davranisa yakin, ama artik momentum/celiski kontrolleri
# hala aktif).
WEIGHTS_NO_TREND_DEFAULT = {"COT": 0.50, "Radar": 0.35, "Tickmill": 0.15}
WEIGHTS_NO_TREND_COT_FRESH = {"COT": 0.60, "Radar": 0.25, "Tickmill": 0.15}

THRESHOLD_STRONG = 0.60
THRESHOLD_NORMAL = 0.25
CONFIDENCE_MIN = 55.0
CONFIDENCE_STRONG = 75.0

CONFLICT_ABS_THRESHOLD = 0.45
CONFLICT_PENALTY = 0.70
WEAK_CONFLICT_PENALTY = 0.85

# TREND ile pozisyonlama/sentiment bilesimi (COT+Radar+Tickmill) ters
# dustugunde devreye giren yeni koruma katmani. Reis'in yasadigi somut
# vaka (ZS: COT skoru +1.0 "GUCLU AL" derken EWMAC trend -1 yonlu, 4
# periyottur surmekte ve guclu (0.85) idi) tam olarak bunun icin var.
TREND_DIVERGENCE_STRENGTH_MIN = 0.30   # bu buyuklugun altindaki trend'e guvenilmez
TREND_DIVERGENCE_PERSISTENCE_SOFT = 2  # >=2 periyot: GUCLU AL/SAT yasak, sadece AL/SAT
TREND_DIVERGENCE_PERSISTENCE_HARD = 4  # >=4 periyot + guclu trend: direkt BEKLE
TREND_DIVERGENCE_CONFIDENCE_PENALTY = 0.65  # soft celiskide guven carpani

COT_FRESH_HOURS = 48
RADAR_TTL_HOURS = 4
TICKMILL_TTL_HOURS = 24
TREND_FRESH_HOURS = 36
COT_MAX_DAYS = 7

# FAZ_2_DATA_HEALTH_OVERRIDE_DISPLAY_V1 (Reis onayi -- 2026-12-30):
# app.py'nin terminal ekraninda data_health/override_applied[] gosterimi
# icin, calculate_signal()'in ZATEN urettigi status_tags listesinden SAF
# bir siniflandirma turetir. YENI bir esik/kural/skor UYDURULMADI -- bu
# etiketler zaten var olan hard-lock blocklarinin (cot_stale_hard,
# cot_variant_conflict, cot_kor_nokta, cot_net_arithmetic_conflict,
# trend_divergence HARD) KENDI urettigi degerler, burada sadece 4'lu bir
# saglik sozlugune (OK/KISMI/STALE/MISMATCH) ve bir override listesine
# YENIDEN PAKETLENIYOR. HICBIR SEKILDE skor/sinyal/confidence'a geri
# yazilmiyor -- SADECE gosterim icin saf, yan etkisiz bir okuma.
#
# locked_penalty_applied (P2_4_KILIT_YILDIZ_BASKILAMA_A2_V1) BILEREK
# burada YOK -- Reis'in 2026-12-22 tarihli acik karari geregi, o alan
# SADECE rapora (email/Telegram) ozel kalir, terminaldeki (app.py)
# goruntuye HICBIR SEKILDE sizmaz (bkz. scripts/send_weekly_cot_report.py
# _build_product_entry() yorumu). Bu izolasyon 2026-12-30'da yeniden
# onaylandi, DEGISTIRILMEDI.
_DATA_HEALTH_MISMATCH_TAGS = frozenset({"HARD_LOCK:TFF_COMBINED", "NET_ARITMETIK_CELISKI"})
_DATA_HEALTH_STALE_TAGS = frozenset({"STALE_COT"})
_OVERRIDE_APPLIED_TAGS = frozenset({
    "STALE_COT", "HARD_LOCK:TFF_COMBINED", "KOR_NOKTA",
    "NET_ARITMETIK_CELISKI", "TREND_CELISKI_HARD",
})


def derive_data_health(status_tags) -> str:
    """SAF turetme: status_tags -> "OK" | "KISMI" | "STALE" | "MISMATCH".
    Oncelik sirasi (Reis onayli sozlesme): MISMATCH > STALE > KISMI > OK.
    Hicbir YENI esik/kural yok -- sadece ZATEN var olan etiketlerin
    4'lu bir kelimeye tasnifi."""
    tags = set(status_tags or [])
    if tags & _DATA_HEALTH_MISMATCH_TAGS:
        return "MISMATCH"
    if tags & _DATA_HEALTH_STALE_TAGS:
        return "STALE"
    if any(str(t).startswith("PARTIAL:") for t in tags):
        return "KISMI"
    return "OK"


def derive_override_applied(status_tags) -> list:
    """SAF turetme: status_tags icindeki, sinyali BEKLE'ye zorlayan
    (hard-lock) etiketlerin alt kumesi -- DUSUK_GUVEN/ZAYIF_SKOR gibi
    tanisal (ama zorlamayan) etiketler DAHIL DEGIL. Sira, status_tags
    icindeki ORIJINAL sirayla korunur (yeni bir oncelik UYDURULMADI)."""
    tags = status_tags or []
    return [t for t in tags if t in _OVERRIDE_APPLIED_TAGS]


def is_data_stale(age_hours, threshold_hours) -> bool:
    """FAZ_2_STALE_YARDIMCI_BIRLESTIRME_V1 (Reis onayi -- 2026-12-30,
    Secenek A): SAF mekanik karsilastirma, HICBIR esik/is kurali
    icermez. Bu dosyadaki UC farkli STALE kavrami (COT_FRESH_HOURS=48h
    yumusak guven cezasi, COT_MAX_DAYS*24=168h sert BEKLE kilidi,
    RADAR_TTL_HOURS/TICKMILL_TTL_HOURS/CTA_FLOW_FRESH_HOURS/
    GAMMA_FRESH_HOURS ayri TTL'ler) ve scripts/send_weekly_cot_report.py
    'nin rapor-seviyesi gorsel STALE_HEADER uyarisi HEPSI bu TEK
    fonksiyonu kullanir -- ama HER cagiran KENDI mevcut esigini
    (DEGISMEDEN) gecirmeye devam eder. Esikler BIRLESTIRILMEDI, sadece
    tekrarlanan "age > threshold" deseni tek yerde yasıyor. Davranis/
    skor/kilit mantigi HICBIR SEKILDE degismedi (pure refactor)."""
    return age_hours > threshold_hours


OFFLIST_CONFIDENCE_CAP = 60.0

# ============================================================
# X HESAPLARI (misterpuertas + juanjesusmontoy) -- 2026-10-28, Reis'in
# "sadece Wayne degil, o uc hesaptan gelen bilgiler de skora dahil olsun"
# talebi uzerine eklendi.
#
# misterpuertas: CTA'larin senaryo bazli beklenen akis TAHMINI (henuz
# gerceklesmemis, projeksiyon) -- bu yuzden Karar Motoru'na ana agirlik
# dagilimina katilan 5. bir "kaynak" olarak degil, hesaplanan skorun
# UZERINE hafif bir harman (blend) olarak ekleniyor. Boylece COT/Radar/
# Tickmill/Trend arasindaki zaten test edilmis denge bozulmuyor.
#
# juanjesusmontoy: SPX gamma rejimi (negatif/pozitif) YONLU bir sinyal
# DEGIL -- "piyasa su an ne kadar oynak/kirilgan" sorusunun cevabi. Bu
# yuzden skor degil, GUVEN CARPANI olarak kullaniliyor. Sadece ES icin
# gecerli (rapor SPX uzerine).
CTA_FLOW_PRODUCT_MAP = {"ES": "SP500", "NQ": "NASDAQ100", "RTY": "RUSSELL2000"}
CTA_FLOW_NORMALIZE_BN = 20.0   # HIPOTEZ: +-20 milyar $ = +-1.0 skor (backtest ile kalibre edilecek)
CTA_FLOW_BLEND_WEIGHT = 0.15   # ana skorun ne kadarinin CTA Flow'a verilecegi
CTA_FLOW_FRESH_HOURS = 7 * 24  # haftalik rapor, 7 gunden eskiyse bayat say

GAMMA_NEGATIVE_CONFIDENCE_MULT = 0.85  # negatif gamma rejimi: guveni kirp
GAMMA_POSITIVE_CONFIDENCE_MULT = 1.0   # pozitif gamma: notr (yapay sisirme yok)
GAMMA_FRESH_HOURS = 7 * 24

# FAZ_2A_KAPSAM_GENISLETME_V1 (Reis onayli): oncesinde her gruptan tek bir
# 'amiral gemisi' urun vardi (ES/NQ/CL/GC/6E). Hazirlik probu (gunluk OI /
# gunluk kapanis / COT haftalik gecmis) TUM 30 urunde (26 gercek + 4 mikro-
# proxy) VAR oldugunu gosterdi -- calculate_signal() zaten hepsinde calisiyordu,
# YENI bir hesap/esik UYDURULMADI. Mikro-proxy'ler (MES/MNQ/MCL/MGC) kendi
# COT'u olmadigi icin BILINCLI OLARAK disarida birakildi (davranislari
# DEGISMEDI -- hala parent sembolden COT PROXY alirlar).
MAJOR_PRODUCTS = [
    "ES", "NQ", "RTY", "YM",
    "CL", "NG", "BZ", "RB", "HO",
    "GC", "SI", "HG", "PL", "PA",
    "6E", "6J", "6B", "6A", "6C", "6S", "DX",
    "ZC", "ZS", "ZW", "ZL", "ZM",
]


# ============================================================
# YARDIMCI
# ============================================================

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_float(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _load_synthesis_snapshot() -> dict:
    f = SNAPSHOTS_DIR / "latest.json"
    if not f.exists():
        return {}
    try:
        with open(f, "r", encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return {}


# ============================================================
# SKOR TOPLAMA
# ============================================================

# P0_MIKRO_PROXY_PARENT_V1 (Reis onayli): CTA Terminali'nin COT export'u
# mikro kontratlari (MES/MNQ/MCL/MGC) ayri sembol olarak hic icermiyor
# (kod kanitiyla dogrulandi, 2026-12-19: cme_cot_raw_export.json'un
# "symbols" anahtarlarinda bu 4 kod hic yok) -- CFTC de COT raporlarinda
# bunlari ayri raporlamiyor zaten (mikro, ayni ana kontratla ayni
# piyasa/pozisyonlanmayi paylasir). Sentetik/uydurma bir mikro COT
# UYDURMAK yerine -- SADECE kendi COT kaydi gercekten hic yoksa
# (KAYIT_YOK) -- ana kontratin GERCEK COT verisi PROXY olarak donduruluyor.
# Ana kontratin TUM fail-closed kilitleri (STALE_COT, HARD_LOCK_VARIANT,
# vb.) proxy uzerinden AYNEN miras aliniyor (ayni published_at/metadata/
# score donduruluyor, calculate_signal() bunlari ana kontratla BIREBIR
# ayni sekilde isler) -- pozisyon buyuklugu/marjin farkina gore HICBIR
# olcekleme YAPILMIYOR. parent_symbol/proxy_source alanlari sadece hangi
# urunun hangi urunun verisini odunc aldigini gostermek icin eklendi.
PROXY_PARENT_MAP = {"MES": "ES", "MNQ": "NQ", "MCL": "CL", "MGC": "GC"}


def _get_cot_data(product: str, pinned_published_at: Optional[str] = None,
                   cot_snapshot_id: Optional[str] = None) -> Dict[str, Any]:
    """
    COT'un TUM yorumunu doner: skor + momentum + konsensus + non_reportable.
    DUZELTME (2026-10-28, Reis'in "ZS GUCLU AL diyor ama fiyat gunlerdir
    dusuyor" raporu sonrasi, kapsamli elden gecirme): oncesinde bu fonksiyon
    (eski adiyla get_cot_score) SADECE net pozisyon buyuklugunu donduruyordu;
    merkez_cot_loader.py'nin hesapladigi "momentum" (ZAYIFLIYOR/GUCLENIYOR/
    SABIT) ve "non_reportable" (ters indikator) alanlari hic okunmuyordu --
    sadece ekranda gosteriliyor, Karar Motoru'nun kendisine hic girmiyordu.
    Simdi hepsini tek seferde okuyup donduruyoruz ki compute_confidence()
    bunlari kullanabilsin.
    """
    # P0_3_REASON_CODE_V1 (Reis onayli, salt-okunur teshis alani): COT
    # verisinin NEDEN eksik/VERI_YOK oldugunu ayirt etmek icin eklenen YENI
    # bir alan -- mevcut score/published_at/consensus/momentum/... alanlarinin
    # HICBIRI DEGISTIRILMEDI, sadece bu teshis alani eklendi. Degerler:
    # "KAYIT_YOK" (source_type=COT kaydi hic yok), "KATEGORI_YOK" (kayit var
    # ama metadata.categories dolu degil -- ornegin cftc_cot.py adaptorunun
    # duz/uyumsuz semasi), "PINNED_UYUMSUZ" (pinned_published_at verildi ama
    # eslesen kayit yok), "OK" (gecerli bir aday bulundu, skor hesaplandi).
    out = {"score": 0.0, "momentum": "SABIT", "consensus": "BILINMIYOR",
           "non_reportable": "YOK", "spread_interpreter": {}, "score_source": "VERI_YOK",
           "published_at": None,  # COT_AGE_HOURS_FROM_EVIDENCE_V1: asagida chosen bulununca doldurulur
           "reason_code": "KAYIT_YOK",  # P0_3_REASON_CODE_V1: varsayilan, asagida guncellenir
           "cot_snapshot_id_used": None}  # P0_2_SNAPSHOT_ID_READ_V1: asagida doldurulur
    try:
        from sources.evidence_pool import global_evidence_pool
        # P0_2_SNAPSHOT_ID_READ_V1 (Reis onayli, dar kapsam -- SADECE COT,
        # Radar/Tickmill versiyonlanmiyor): cot_snapshot_id verildiyse canli
        # "evidence" tablosu yerine DOGRUDAN evidence_history'den o TAM
        # gecmis kaydi oku -- pinned_published_at'in yapamadigi (icerik de
        # garantili eski hali) islevi gorur. Bulunamazsa fail-closed:
        # SESSIZCE canli veriye DUSULMEZ, SNAPSHOT_NOT_FOUND ile VERI_YOK
        # donulur -- uydurma YOK.
        if cot_snapshot_id is not None:
            _snap = global_evidence_pool.get_by_snapshot_id(cot_snapshot_id)
            if _snap is None or _snap.get("source_type") != "COT":
                out["reason_code"] = "SNAPSHOT_NOT_FOUND"
                return out
            evs = [_snap]
        else:
            evs = [e for e in global_evidence_pool.get_evidence_for_product(product)
                   if e.get("source_type") == "COT"]
        if not evs:
            # P0_MIKRO_PROXY_PARENT_V1: kendi COT kaydi hic yoksa VE bu bir
            # mikro kontratsa, ana kontratin GERCEK verisini (ayni fail-closed
            # kilitleriyle) proxy olarak kullan -- sentetik veri UYDURULMUYOR.
            parent = PROXY_PARENT_MAP.get(product.upper().strip())
            if parent:
                proxy_out = dict(_get_cot_data(parent, pinned_published_at=pinned_published_at))
                proxy_out["parent_symbol"] = parent
                proxy_out["proxy_source"] = "PROXY_PARENT"
                return proxy_out
            return out

        # Kategorili kayitlari bul (MERKEZ), en yeni tarihli olani sec
        candidates = []
        for e in evs:
            meta = e.get("metadata") or {}
            if isinstance(meta, dict) and meta.get("categories"):
                candidates.append(e)

        if not candidates:
            out["reason_code"] = "KATEGORI_YOK"  # P0_3_REASON_CODE_V1
            return out

        # MADDE21_22_PINNED_PUBLISHED_AT_V1 (Reis onayli, salt-okunur
        # secenek 1): bir caller (rapor) belirli bir published_at'e
        # SABITLENMEK isterse, SADECE o tarihe sahip adaylar arasindan
        # sec. Eslesen yoksa -- baska bir haftaya SESSIZCE dusmek yerine
        # -- fail-closed: VERI_YOK (out, published_at bos) donuyoruz.
        # pinned_published_at verilmezse (varsayilan None) davranis HIC
        # degismiyor -- her zamanki "en yeni published_at'li kaydi sec".
        if pinned_published_at is not None:
            candidates = [c for c in candidates if c.get("published_at") == pinned_published_at]
            if not candidates:
                out["reason_code"] = "PINNED_UYUMSUZ"  # P0_3_REASON_CODE_V1
                return out

        # En yeni published_at'li kaydi sec
        candidates.sort(key=lambda x: x.get("published_at") or "", reverse=True)
        chosen = candidates[0]
        meta = chosen.get("metadata") or {}
        out["published_at"] = chosen.get("published_at")  # COT_AGE_HOURS_FROM_EVIDENCE_V1
        out["reason_code"] = "OK"  # P0_3_REASON_CODE_V1
        # P0_2_SNAPSHOT_ID_READ_V1: cot_snapshot_id ile mi geldik (zaten
        # biliniyor), yoksa canli yoldan mi (bu durumda SECILEN kaydin
        # KENDI snapshot_id'sini -- evidence_history yazarken kullanilan
        # ayni formul, evidence_id@ingested_at -- geriye dondur ki
        # log_signal() karar anini ILERIDE bu ID ile tam geri okuyabilsin).
        if cot_snapshot_id is not None:
            out["cot_snapshot_id_used"] = cot_snapshot_id
        elif chosen.get("evidence_id") and chosen.get("ingested_at"):
            out["cot_snapshot_id_used"] = f"{chosen['evidence_id']}@{chosen['ingested_at']}"
        # MADDE23_HARD_LOCK_VARIANT_V1: merkez_cot_loader.py'nin isaretledigi
        # TFF/Combined (report_variant) celiski bayragi -- YENI bir hesap
        # degil, sadece evidence metadata'sindan tasiniyor.
        out["variant_conflict"] = bool(meta.get("variant_conflict", False))

        interp = meta.get("interpreter", {}) or {}
        out["momentum"] = interp.get("momentum", "SABIT")
        out["consensus"] = interp.get("consensus", "BILINMIYOR")
        out["non_reportable"] = interp.get("non_reportable", "YOK")
        # FAZ_B_5_NET_ARITMETIK_CELISKI_V1 (Reis talebi, Faz B madde 5): sources/
        # cot_interpreter.py::interpret() ZATEN hesapladi -- YENI bir hesap
        # degil, sadece evidence metadata'sindan tasiniyor.
        out["net_arithmetic_conflict"] = bool(interp.get("net_arithmetic_conflict", False))

        # DUZELTME (2026-12-07, Reis'in acik talimati: "karar motorunda cot
        # raporlari tarafindan gelen veriye en cok katkiyi spread/leveraged
        # veya managed money bolumunden gelen sonuc yapsin"): spread_interpreter
        # (bkz. sources/cot_spread_interpreter.py) -- Leveraged Funds/Managed
        # Money'nin spread + Net/OI senaryosundan turetilen skor -- artik COT
        # skorunun BIRINCIL kaynagi. Veri yoksa (eski hafta, eksik alan) asla
        # uydurma deger kullanilmiyor, asagidaki eski net/OI yontemine
        # FAIL-CLOSED dusuluyor.
        spread_interp = meta.get("spread_interpreter") or {}
        out["spread_interpreter"] = spread_interp

        # Fallback zinciri
        primary = interp.get("primary_category", "LEVERAGED_FUNDS")
        cats = meta.get("categories", {})

        fallback_order = [primary, "MANAGED_MONEY", "LEVERAGED_FUNDS",
                          "SWAP_DEALER", "OTHER_REPORTABLE", "OTHER_REPORTABLES"]

        net = 0.0
        for cat_name in fallback_order:
            cat = cats.get(cat_name, {})
            long_v = _safe_float(cat.get("long"))
            short_v = _safe_float(cat.get("short"))
            candidate_net = long_v - short_v
            if candidate_net != 0:
                net = candidate_net
                break

        # Hala sifirsa, ilk dolu kategoriyi al
        if net == 0.0:
            for cat_name, cat in cats.items():
                long_v = _safe_float(cat.get("long"))
                short_v = _safe_float(cat.get("short"))
                if long_v + short_v > 0:
                    net = long_v - short_v
                    break

        # DUZELTME (2026-11-12, Reis onayli, "COT: -1.000 her zaman boyle
        # mi cikiyor" sorusu sonrasi): ESKIDEN net sabit /200000.0'a
        # bolunuyordu -- bu TEK bir sayi, TUM urunler icin ayniydi. ES
        # gibi likit urunlerde Leveraged Funds net'i rutin olarak yuz
        # binlerce kontrat oldugu icin bu HER ZAMAN -1.000/+1.000'a
        # yapisiyordu (gercek bir -1..+1 olcek DEGIL, fiilen ikili/binary
        # bir sinyal gibi davraniyordu, urunler arasi KIYASLANAMAZDI).
        # Artik net, o urunun kendi toplam acik pozisyonuna (Open
        # Interest) oraniyla olceklendiriliyor -- urunler arasi adil,
        # dogrudan ve COT analizinde standart bir teknik ("net, OI'nin
        # % kaci" okumasi). OI yoksa/gecersizse (0, None, negatif), eski
        # /200000 formulune SESSIZCE/GUVENLI sekilde dusuyoruz (davranis
        # asla patlamaz, sadece daha kaba bir tahmine doner).
        #
        # BILINCLI SINIR: bu YON/buyukluk skorudur, EKSTREMITE (bugunku
        # pozisyonun urunun KENDI son haftalarina gore ne kadar gergin
        # oldugu) DEGILDIR -- o ayri bir olcum (bkz. sources/cot_extremity.py)
        # ve KARAR MOTORU'nun ana skoruna BILINCLI olarak KARISTIRILMAZ
        # (composite-score yasagi, CTA Terminal'deki LOCKED kuralla ayni
        # disiplin).
        oi = _safe_float(meta.get("open_interest"))
        # FAZ_A_3_KOR_NOKTA_LOCK_V1 (Reis onayli, Faz A madde 3): COT
        # kesim gunu OI'sini (cutoff_oi) disari surfaces ediyoruz --
        # calculate_signal() bunu sources/cot_structural.py'nin ZATEN
        # VAR OLAN Post-Cutoff Delta OI metrigiyle (POST_CUTOFF_OI_ALERT_PCT=5.0)
        # karsilastiracak. Skor hesabi DEGISMEDI.
        out["open_interest"] = oi
        legacy_score: float
        if oi and oi > 0:
            legacy_score = max(-1.0, min(1.0, net / oi))
        else:
            legacy_score = max(-1.0, min(1.0, net / 200000.0))

        spread_score = spread_interp.get("spread_score")
        if spread_score is not None:
            out["score"] = max(-1.0, min(1.0, float(spread_score)))
            out["score_source"] = "SPREAD_NET_OI"
        else:
            # Spread/Net-OI verisi eksik (ornek: ilk hafta, OI yok) --
            # fail-closed: eski net/OI yontemine sessizce geri dus.
            out["score"] = legacy_score
            out["score_source"] = "LEGACY_NET_OI"

        return out
    except Exception:
        return out


def get_cot_score(product: str) -> float:
    """COT skoru -1..+1 (LEVERAGED_FUNDS / MANAGED_MONEY net'inden)."""
    return _get_cot_data(product)["score"]


def _cot_age_hours_from_published_at(published_at) -> float:
    """COT_AGE_HOURS_FROM_EVIDENCE_V1: COT evidence kaydinin published_at'inden (YYYY-MM-DD veya
    ISO 8601) simdiye (UTC) kadar gecen saati hesaplar. Deger yoksa/parse
    edilemezse FAIL-CLOSED: 999.0 doner (compute_weighted_score()'un KENDI
    imza varsayilaniyla AYNI, yeni bir sayi UYDURULMADI -- 'veri yoksa cok
    bayat say' demek, asla 'veri yoksa taze say' DEGIL)."""
    if not published_at:
        return 999.0
    s = str(published_at).strip()
    for fmt_try in (s, s + "T00:00:00+00:00"):
        try:
            dt = datetime.fromisoformat(fmt_try.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            delta = datetime.now(timezone.utc) - dt
            return max(0.0, delta.total_seconds() / 3600.0)
        except (ValueError, TypeError):
            continue
    return 999.0


def get_cot_spread_info(product: str) -> Dict[str, Any]:
    """COT RAPORU panelindeki yeni spread/Net-OI gostergesi icin: skorun
    hangi kaynaktan (SPREAD_NET_OI / LEGACY_NET_OI) geldigi + tum ayrinti.
    Hicbir zaman exception firlatmaz, veri yoksa bos/None alanlar doner."""
    data = _get_cot_data(product)
    return {
        "score_source": data.get("score_source", "VERI_YOK"),
        **(data.get("spread_interpreter") or {}),
    }


def get_cot_extremity_info(product: str) -> Dict[str, Any]:
    """COT pozisyonunun kendi gecmisine gore ekstremite bilgisini doner
    (bkz. sources/cot_extremity.py docstring'i) -- KARAR MOTORU skoruna
    KARISMAZ, sadece ekranda ayri baglam/uyari olarak gosterilir. Hicbir
    durumda exception firlatmaz."""
    try:
        return get_cot_extremity(product)
    except Exception:
        return {"extremity_level": None, "weeks_available": 0,
                "status": "YETERSIZ", "current_report_date": None}


def get_cot_momentum(product: str) -> str:
    """COT'un hafta-ustu-hafta momentumu: GUCLENIYOR / ZAYIFLIYOR / SABIT."""
    return _get_cot_data(product)["momentum"]


def get_radar_score(product: str) -> float:
    """Radar skoru -0.75..+0.75 (synthesis snapshot'tan)."""
    snap = _load_synthesis_snapshot()
    results = snap.get("results", {})
    r = results.get(product) or results.get(product.upper())
    if not r:
        return 0.0
    score = _safe_float(r.get("score"))
    return max(-0.75, min(0.75, score))


def get_tickmill_score(product: str) -> float:
    """
    Tickmill RSS'ten sentiment skoru (-1..+1).
    data/rss/*.json dosyalarindan okur (GitHub Actions zaten cekiyor).

    DUZELTME (2026-10-28, Reis'in "Tickmill skorlamasi cok onemli, en saglam
    nasil olur" talebi sonrasi): Rapor icerikleri incelendi, 3 sorun bulundu
    ve duzeltildi:
      1) data/rss/rss_latest.json adinda, icerigi 2 hafta bayat (9-14 Ekim)
         bir dosya "latest" isminden dolayi alfabetik siralamada hep ilk
         sirada geliyordu, "son 10 dosya" penceresinin bir slotunu bosa
         harciyordu -- glob deseni artik bu dosyayi disliyor, sadece
         rss_YYYYMMDD_HHMMSS.json formatindaki gercek tarihli dosyalari aliyor.
      2) Bazi Tickmill makaleleri ("USDCHF H4 | Bearish momentum building" gibi
         teknik setup raporlari) govde metninde ACIK ve GUVENILIR bir
         "Type: Bullish/Bearish ..." alani iceriyor -- bu artik basit kelime
         sayimindan ONCE kontrol ediliyor ve bulunursa AGIRLIKLI/kesin sinyal
         olarak sayiliyor (kelime sayimina girmeden).
      3) "Top 5 Tips for Trading...", "Common Mistakes Traders Make..." gibi
         SAF EGITIM icerigi (yon tasimayan, evergreen makaleler) artik
         basliktan taninip TAMAMEN HARIC TUTULUYOR -- eskiden bunlar da
         kelime sayimina giriyordu, gurultu yaratiyordu.
      4) Basit bir OLUMSUZLAMA kontrolu eklendi -- "not bullish" gibi
         ifadelerde yakalanan kelimenin hemen oncesinde "not/no/despite/n't"
         gibi bir olumsuzlayici varsa oy TERS CEVRILIYOR.
      5) Baslikta gecen yon kelimeleri govdedekinden DAHA AGIRLIKLI sayiliyor
         (basliklar genelde net/kasitli, govde metin daha gurultulu).
    """
    import glob
    import json as _json
    import re as _re

    EGITIM_ICERIK_DESENLERI = [
        "tips for trading", "common mistakes", "how to trade",
        "beginner's guide", "beginners guide", "guide to trading",
    ]
    TYPE_ALANI_RE = _re.compile(r"type:\s*(bullish|bearish)", _re.IGNORECASE)
    OLUMSUZLAYICILAR = ["not ", "no ", "n't ", "despite ", "fails to ", "unable to "]

    def _olumsuzlanmis_mi(text: str, kelime: str, konum: int) -> bool:
        pencere_baslangic = max(0, konum - 25)
        pencere = text[pencere_baslangic:konum]
        return any(o in pencere for o in OLUMSUZLAYICILAR)

    def _agirlikli_say(text: str, kelime_listesi: list, agirlik: float) -> float:
        toplam = 0.0
        for kelime in kelime_listesi:
            for m in _re.finditer(_re.escape(kelime), text):
                oy = -agirlik if _olumsuzlanmis_mi(text, kelime, m.start()) else agirlik
                toplam += oy
        return toplam

    # Ürün → keyword eşlemesi
    PRODUCT_KEYWORDS = {
        "ES": ["s&p 500", "s&p500", "sp500", "spx", "e-mini s&p", "s&p"],
        "NQ": ["nasdaq", "ndx", "nas100"],
        "YM": ["dow", "djia", "us30"],
        "RTY": ["russell", "rut"],
        "NK": ["nikkei", "jp225"],
        "ZT": ["2-year", "2y note", "ust 2y"],
        "ZF": ["5-year", "5y note", "ust 5y"],
        "ZN": ["10-year", "10y note", "ust 10y", "us10y", "treasury"],
        "ZB": ["30-year", "30y bond", "ust bond"],
        "UB": ["ultra bond"],
        "ZQ": ["fed funds"],
        "6E": ["eurusd", "eur/usd", "euro", "eur "],
        "6J": ["usdjpy", "jpy", "yen"],
        "6B": ["gbpusd", "sterling", "cable", "gbp"],
        "6A": ["audusd", "aussie", "aud/usd", "aud "],
        "6C": ["usdcad", "loonie", "cad/usd", "cad "],
        "6N": ["nzdusd", "kiwi", "nzd"],
        "6S": ["usdchf", "swissy", "swiss franc", "chf"],
        "DXY": ["dxy", "dollar index", "us dollar"],
        "CL": ["crude", "wti", "oil"],
        "NG": ["natural gas", "natgas", "nat gas", "gas "],
        "HO": ["heating oil", "ulsd"],
        "RB": ["rbob", "gasoline"],
        "BZ": ["brent"],
        "GC": ["gold", "xauusd", "xau"],
        "SI": ["silver", "xagusd", "xag"],
        "HG": ["copper"],
        "PL": ["platinum"],
        "PA": ["palladium"],
        "ZC": ["corn"],
        "ZS": ["soybean"],
        "ZW": ["wheat"],
        "ZM": ["soybean meal"],
        "ZL": ["soybean oil"],
        "KE": ["kansas wheat", "hrw"],
    }

    BULL = ["bullish", "buy", "long", "upside", "rally", "risk on",
            "constructive", "outperform", "overweight", "higher"]
    BEAR = ["bearish", "sell", "short", "downside", "selloff",
            "risk off", "defensive", "underweight", "caution", "lower"]

    try:
        # En son 10 RSS dosyasini oku (en yeni once). SADECE gercek tarihli
        # anlik-goruntu dosyalarini al (rss_YYYYMMDD_HHMMSS.json) --
        # "rss_latest.json" gibi tarihsiz/bayat arsiv dosyalarini DISLA,
        # cunku adi "latest" oldugu icin alfabetik siralamada hep ilk sirada
        # cikip gercek en-yeni-10 penceresinin bir slotunu bosa harciyordu.
        rss_files = sorted(
            glob.glob(str(DATA_DIR / "rss" / "rss_20*.json")), reverse=True
        )[:10]
        if not rss_files:
            return 0.0

        product_kw = PRODUCT_KEYWORDS.get(product, [])
        if not product_kw:
            return 0.0

        skor_toplam = 0.0
        for rss_file in rss_files:
            try:
                with open(rss_file, "r", encoding="utf-8") as f:
                    items = _json.load(f)
            except Exception:
                continue

            if not isinstance(items, list):
                continue

            for item in items:
                if not isinstance(item, dict):
                    continue
                if item.get("source") != "Tickmill":
                    continue

                title = (item.get("title_en") or item.get("title_tr") or "").lower()
                content = (item.get("content_en") or item.get("content_tr") or "").lower()
                text = title + " " + content

                # Saf egitim/evergreen icerigi (yon tasimiyor) tamamen disla.
                if any(p in title for p in EGITIM_ICERIK_DESENLERI):
                    continue

                if not any(kw in text for kw in product_kw):
                    continue

                # 1. ONCELIK: yapilandirilmis "Type: Bullish/Bearish" alani --
                # en guvenilir sinyal, bulunursa kesin/agirlikli oy olarak say
                # ve bu makale icin kelime sayimina hic girme (cifte sayim
                # onlenir).
                type_eslesme = TYPE_ALANI_RE.search(content)
                if type_eslesme:
                    yon = type_eslesme.group(1).lower()
                    skor_toplam += 3.0 if yon == "bullish" else -3.0
                    continue

                # 2. Baslik kelimeleri govdedekinden daha agirlikli (baslik
                # genelde net/kasitli, govde metin daha gurultulu), basit
                # olumsuzlama kontroluyle birlikte.
                skor_toplam += _agirlikli_say(title, BULL, 2.0)
                skor_toplam -= _agirlikli_say(title, BEAR, 2.0)
                skor_toplam += _agirlikli_say(content, BULL, 1.0)
                skor_toplam -= _agirlikli_say(content, BEAR, 1.0)

        if skor_toplam == 0.0:
            return 0.0

        # -1..+1 araligina normalize et (agirlikli toplam her makalede en
        # fazla birkaç puan katabildigi icin, makul bir bolen ile sikistir).
        score = skor_toplam / (abs(skor_toplam) + 4.0)
        return max(-1.0, min(1.0, score))
    except Exception:
        return 0.0


def _file_age_hours(path: Path) -> float:
    try:
        mtime = path.stat().st_mtime
        return (datetime.now(timezone.utc).timestamp() - mtime) / 3600.0
    except Exception:
        return 999.0


def get_cta_flow_data(product: str) -> Dict[str, Any]:
    """
    misterpuertas'in CTA Flow senaryo tahmininden -1..+1 skor uretir.
    'xw_flat' (1 haftalik, 'duz kalirsa' baz senaryo) kullanilir -- en
    yakin vadeli ve en az spekulatif varsayim. Rapor ES/NQ/RTY disinda
    bir urun icin veri icermiyorsa veya urun bu uc harften biri degilse
    notr/UNAVAILABLE doner. ASLA exception firlatmaz.
    """
    out = {"score": 0.0, "freshness": "UNAVAILABLE", "age_hours": 999.0,
           "raw_flat_bn": None, "report_date": None}
    key = CTA_FLOW_PRODUCT_MAP.get(product.upper().strip())
    if not key:
        return out
    try:
        path = DATA_DIR / "latest_misterpuertas_analysis.json"
        if not path.is_file():
            return out
        age_hours = _file_age_hours(path)
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        entry = (data.get("products") or {}).get(key)
        if not entry:
            return out
        flat = entry.get("1w_flat")
        if flat is None:
            return out
        flat = _safe_float(flat)
        score = max(-1.0, min(1.0, flat / CTA_FLOW_NORMALIZE_BN))
        freshness = "STALE" if is_data_stale(age_hours, CTA_FLOW_FRESH_HOURS) else "OK"
        out.update({
            "score": score, "freshness": freshness, "age_hours": round(age_hours, 2),
            "raw_flat_bn": flat, "report_date": data.get("report_date"),
        })
        return out
    except Exception:
        return out


def get_gamma_regime_data(product: str) -> Dict[str, Any]:
    """
    juanjesusmontoy'un haftalik SPX gamma raporundan rejim bilgisini
    doner. YONLU DEGIL -- sadece ES icin gecerli (rapor SPX uzerine) ve
    sadece GUVEN CARPANI olarak kullanilir (bkz. calculate_signal).
    ASLA exception firlatmaz.
    """
    out = {"regime": None, "freshness": "UNAVAILABLE", "age_hours": 999.0,
           "confidence_mult": 1.0, "put_wall": None, "call_wall": None,
           "gamma_flip": None, "spx_price": None, "report_date": None}
    if product.upper().strip() != "ES":
        return out
    try:
        path = DATA_DIR / "latest_montoya_analysis.json"
        if not path.is_file():
            return out
        age_hours = _file_age_hours(path)
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        regime = data.get("regime")
        freshness = "STALE" if is_data_stale(age_hours, GAMMA_FRESH_HOURS) else "OK"
        mult = 1.0
        if freshness == "OK":
            if regime == "negative":
                mult = GAMMA_NEGATIVE_CONFIDENCE_MULT
            elif regime == "positive":
                mult = GAMMA_POSITIVE_CONFIDENCE_MULT
        out.update({
            "regime": regime, "freshness": freshness, "age_hours": round(age_hours, 2),
            "confidence_mult": mult, "put_wall": data.get("put_wall"),
            "call_wall": data.get("call_wall"), "gamma_flip": data.get("gamma_flip"),
            "spx_price": data.get("spx_price"), "report_date": data.get("report_date"),
        })
        return out
    except Exception:
        return out


# ============================================================
# CELISKI
# ============================================================

def detect_conflict(cot_score: float, radar_score: float) -> tuple:
    if (abs(cot_score) > CONFLICT_ABS_THRESHOLD and
        abs(radar_score) > CONFLICT_ABS_THRESHOLD and
        cot_score * radar_score < 0):
        return True, ["COT", "Radar"], CONFLICT_PENALTY
    if cot_score * radar_score < 0:
        return False, ["COT", "Radar"], WEAK_CONFLICT_PENALTY
    return False, [], 1.0


def detect_trend_divergence(sentiment_composite: float, trend_data: dict) -> tuple:
    """
    YENI (2026-10-28): COT+Radar+Tickmill'in birlesik yonu (pozisyonlama +
    sentiment -- geriye donuk/haber tabanli) ile EWMAC fiyat trendinin
    (su anki gercek fiyat hareketi) ters dustugu durumu yakalar.

    Reis'in yasadigi somut vaka: ZS'de COT skoru +1.0 (GUCLU AL diyordu)
    AMA EWMAC trend yonu -1, 4 periyottur suruyordu ve buyuklugu 0.85
    (guclu). Bu fonksiyon boyle bir durumu "HARD" olarak etiketleyip
    calculate_signal() icinde sinyali BEKLE'ye zorluyor.

    Doner: (seviye, confidence_carpani)
      seviye: "NONE" | "WEAK" | "SOFT" | "HARD"
      NONE  -> trend yok/guvenilmez/ayni yonde, mudahale yok (carpan 1.0)
      WEAK  -> celisik ama trend henuz kisa surmus/zayif, hafif penaltı
      SOFT  -> celisik + trend >=2 periyottur suruyor -> GUCLU AL/SAT yasak
      HARD  -> celisik + trend >=4 periyottur suruyor + guclu -> BEKLE'ye zorla
    """
    direction = trend_data.get("direction", 0)
    strength = trend_data.get("strength", 0.0)
    persistence = trend_data.get("persistence", 0)
    freshness = trend_data.get("freshness", "UNAVAILABLE")

    if freshness != "OK" or direction == 0 or strength < TREND_DIVERGENCE_STRENGTH_MIN:
        return "NONE", 1.0

    sentiment_sign = 1 if sentiment_composite > 0 else (-1 if sentiment_composite < 0 else 0)
    if sentiment_sign == 0 or sentiment_sign == direction:
        return "NONE", 1.0

    if persistence >= TREND_DIVERGENCE_PERSISTENCE_HARD and strength >= 0.5:
        return "HARD", 0.0
    if persistence >= TREND_DIVERGENCE_PERSISTENCE_SOFT:
        return "SOFT", TREND_DIVERGENCE_CONFIDENCE_PENALTY
    return "WEAK", 0.85


# ============================================================
# SKOR
# ============================================================

def compute_weighted_score(cot_score, radar_score, tickmill_score, trend_score,
                           cot_age_hours=999, trend_freshness="UNAVAILABLE"):
    trend_ok = trend_freshness == "OK"
    if trend_ok:
        weights = (WEIGHTS_COT_FRESH if cot_age_hours <= COT_FRESH_HOURS
                   else WEIGHTS_DEFAULT).copy()
        raw = (weights["COT"] * cot_score +
               weights["Radar"] * radar_score +
               weights["Tickmill"] * tickmill_score +
               weights["Trend"] * trend_score)
    else:
        weights = (WEIGHTS_NO_TREND_COT_FRESH if cot_age_hours <= COT_FRESH_HOURS
                   else WEIGHTS_NO_TREND_DEFAULT).copy()
        weights = dict(weights, Trend=0.0)
        raw = (weights["COT"] * cot_score +
               weights["Radar"] * radar_score +
               weights["Tickmill"] * tickmill_score)
    return raw, weights


def compute_confidence(cot_score, radar_score, tickmill_score, is_conflict,
                       cot_age_hours, radar_age_hours, tickmill_age_hours,
                       non_rep_confirms=False, cot_momentum="SABIT",
                       trend_divergence_penalty=1.0):
    signs = [
        1 if cot_score > 0 else (-1 if cot_score < 0 else 0),
        1 if radar_score > 0 else (-1 if radar_score < 0 else 0),
        1 if tickmill_score > 0 else (-1 if tickmill_score < 0 else 0),
    ]
    nonzero = [s for s in signs if s != 0]
    if nonzero:
        dominant = max(set(nonzero), key=nonzero.count)
        uyum = nonzero.count(dominant) / 3.0
    else:
        uyum = 0.0

    # P2_2_SECENEK_A_V1 (2026-12-22, Reis onayli): tekli esikler (cot>0.5,
    # radar>0.4) yerine 2-kademeli bantlara gecildi -- amac, farkli guc
    # seviyelerindeki sinyallerin ayni 'kalite' puanina (ve dolayisiyla ayni
    # guven %'sine) dusup birbirinden ayrisamamasi sorununu azaltmak. Ayrica
    # tickmill_score icin YENI bir bant eklendi (eskiden kalite'ye HIC
    # girmiyordu, sadece uyum'a giriyordu). Agirliklar (0.40/0.30/0.20/0.10)
    # ve mutlak-deger disiplini DEGISMEDI.
    def _bant_bonusu(deger, guclu_esik, guclu_bonus, zayif_esik, zayif_bonus):
        mutlak = abs(deger)
        if mutlak > guclu_esik:
            return guclu_bonus
        if mutlak > zayif_esik:
            return zayif_bonus
        return 0.0

    kalite = 0.5
    kalite += _bant_bonusu(cot_score, 0.6, 0.20, 0.3, 0.10)
    kalite += _bant_bonusu(radar_score, 0.6, 0.20, 0.3, 0.10)
    kalite += _bant_bonusu(tickmill_score, 0.5, 0.10, 0.25, 0.05)
    if non_rep_confirms:
        kalite += 0.1
    # YENI: COT'un kendi hafta-ustu-hafta momentumu artik hesaba katiliyor.
    # Onceden bu bilgi sadece ekranda duruyordu -- buyuk ama ZAYIFLAYAN bir
    # pozisyon yuksek "kalite" puani alip gercekte oldugundan daha guvenilir
    # gorunuyordu.
    if cot_momentum == "ZAYIFLIYOR":
        kalite -= 0.15
    elif cot_momentum == "GUCLENIYOR":
        kalite += 0.05
    kalite = max(0.0, min(1.0, kalite))

    tazelik = 1.0
    if is_data_stale(cot_age_hours, COT_FRESH_HOURS):
        tazelik -= 0.2
    if is_data_stale(radar_age_hours, RADAR_TTL_HOURS):
        tazelik -= 0.3
    if is_data_stale(tickmill_age_hours, TICKMILL_TTL_HOURS):
        tazelik -= 0.2
    tazelik = max(0.0, tazelik)

    celiski = 1.0 if is_conflict else 0.0

    conf = (0.40 * uyum + 0.30 * kalite + 0.20 * tazelik + 0.10 * (1 - celiski)) * 100.0
    # YENI: TREND ile sentiment bilesimi celisiyorsa guveni ayrica kirp.
    conf *= trend_divergence_penalty
    return round(conf, 1)


def classify_signal(score: float, confidence: float, trend_divergence: str = "NONE") -> str:
    if confidence < CONFIDENCE_MIN:
        return "BEKLE"
    # YENI: TREND ile celiski HARD ise -- yani fiyat, sentiment'in tam
    # tersine, guclu ve kalici bir trendle gidiyorsa -- hicbir skor/guven
    # kombinasyonu bunu "AL/SAT"a cevirmesin, direkt BEKLE.
    if trend_divergence == "HARD":
        return "BEKLE"
    if score >= THRESHOLD_STRONG and confidence >= CONFIDENCE_STRONG:
        # SOFT celiskide (trend >=2 periyottur ters yonde) "GUCLU" etiketi
        # yasak -- en fazla normal AL/SAT.
        if trend_divergence == "SOFT":
            return "AL"
        return "GÜÇLÜ AL"
    if score >= THRESHOLD_NORMAL:
        return "AL"
    if score <= -THRESHOLD_STRONG and confidence >= CONFIDENCE_STRONG:
        if trend_divergence == "SOFT":
            return "SAT"
        return "GÜÇLÜ SAT"
    if score <= -THRESHOLD_NORMAL:
        return "SAT"
    return "BEKLE"


def classify_signal_type(weights: dict) -> tuple:
    cot_w = weights.get("COT", 0)
    radar_w = weights.get("Radar", 0)
    if cot_w > 0.40 and radar_w <= 0.30:
        return "cot_based", "cot", "until_new_cot"
    if radar_w > 0.30 and cot_w <= 0.45:
        return "radar_based", "radar", "4h"
    return "mixed", "cot", "mixed"


# ============================================================
# ANA FONKSIYON
# ============================================================

def calculate_signal(product, *, is_offlist=False, price_at_signal=None,
                     atr_at_signal=None, cot_age_hours=None, radar_age_hours=0.0,
                     tickmill_age_hours=0.0, non_rep_confirms=False,
                     pinned_published_at=None, cot_snapshot_id=None):
    product = product.upper().strip()

    # MADDE21_22_PINNED_PUBLISHED_AT_V1: varsayilan None ile tamamen
    # degismiyor -- bkz. _get_cot_data()'daki aciklama.
    # P0_2_SNAPSHOT_ID_READ_V1 (Reis onayli): cot_snapshot_id de varsayilan
    # None -- verilmezse davranis HIC degismiyor, mevcut canli/pinned yol
    # aynen calisir.
    _cot_data_raw = _get_cot_data(product, pinned_published_at=pinned_published_at,
                                  cot_snapshot_id=cot_snapshot_id)
    cot_score = _cot_data_raw["score"]
    cot_momentum = _cot_data_raw["momentum"]
    cot_spread_info = {
        "score_source": _cot_data_raw.get("score_source", "VERI_YOK"),
        **(_cot_data_raw.get("spread_interpreter") or {}),
    }
    if cot_age_hours is None:
        # COT_AGE_HOURS_FROM_EVIDENCE_V1: ne rapor ne terminal bu parametreyi hic geciyordu --
        # artik evidence'in KENDI published_at'inden hesaplaniyor, YENI bir
        # kaynak/sure UYDURULMADI.
        cot_age_hours = _cot_age_hours_from_published_at(_cot_data_raw.get("published_at"))
    radar_score = get_radar_score(product)
    tickmill_score = get_tickmill_score(product)
    trend_data = get_trend_data(product)
    trend_score = trend_data["score"]

    # P0_2_EVIDENCE_REFS_V1 (Reis onayli): Radar/Tickmill kanitinin GERCEK
    # dosya yasini olcer. P2_2_SHADOW_REAL_AGES_V1 (Reis onayli) bu olcumu
    # asagida bir GOLGE guven hesabinda da kullanir -- CANLI confidence/
    # signal HESABINI ETKILEMEZ (compute_confidence()'a hala eski
    # radar_age_hours/tickmill_age_hours parametreleri -- varsayilan 0.0 --
    # geciliyor, DEGISTIRILMEDI).
    _radar_snapshot_path = SNAPSHOTS_DIR / "latest.json"
    _radar_evidence_age_hours = (
        _file_age_hours(_radar_snapshot_path) if _radar_snapshot_path.exists() else None
    )
    _tickmill_latest_file = None
    _tickmill_evidence_age_hours = None
    try:
        import glob as _glob_p02
        _rss_files_p02 = sorted(
            _glob_p02.glob(str(DATA_DIR / "rss" / "rss_20*.json")), reverse=True
        )
        if _rss_files_p02:
            _tickmill_latest_file = Path(_rss_files_p02[0]).name
            _tickmill_evidence_age_hours = _file_age_hours(Path(_rss_files_p02[0]))
    except Exception:
        pass

    is_conflict, conflict_sources, penalty = detect_conflict(cot_score, radar_score)

    raw_score, weights = compute_weighted_score(
        cot_score, radar_score, tickmill_score, trend_score,
        cot_age_hours=cot_age_hours, trend_freshness=trend_data["freshness"])

    # YENI: TREND, sentiment bilesiminin (COT+Radar+Tickmill, agirliksiz
    # -- sadece YON icin) tam tersini, guclu ve kalici sekilde gosteriyorsa
    # tespit et. Reis'in ZS vakasi tam olarak buydu.
    sentiment_composite = cot_score + radar_score + tickmill_score
    trend_divergence, trend_penalty = detect_trend_divergence(sentiment_composite, trend_data)

    # YENI (2026-10-28): misterpuertas'in CTA Flow senaryo tahmini --
    # sadece ES/NQ/RTY icin ve sadece taze veri varsa, ana skorun uzerine
    # hafif bir harman (blend) olarak ekleniyor. Ana COT/Radar/Tickmill/
    # Trend dengesini bozmamak icin AGIRLIK DAGILIMINA degil, sonuc
    # skora ekleniyor.
    cta_flow_data = get_cta_flow_data(product)
    if cta_flow_data["freshness"] == "OK":
        raw_score = (raw_score * (1 - CTA_FLOW_BLEND_WEIGHT) +
                     cta_flow_data["score"] * CTA_FLOW_BLEND_WEIGHT)
        raw_score = max(-1.0, min(1.0, raw_score))

    if is_conflict:
        raw_score = 0.0
    final_score = raw_score

    confidence = compute_confidence(cot_score, radar_score, tickmill_score,
                                    is_conflict, cot_age_hours, radar_age_hours,
                                    tickmill_age_hours, non_rep_confirms,
                                    cot_momentum=cot_momentum,
                                    trend_divergence_penalty=trend_penalty)
    confidence = confidence * penalty

    # YENI (2026-10-28): juanjesusmontoy'un SPX gamma rejimi -- YONLU
    # DEGIL, sadece ES icin bir guven carpani. Negatif gamma = piyasa daha
    # kirilgan/oynak = sinyale daha az guven.
    gamma_data = get_gamma_regime_data(product)
    if gamma_data["freshness"] == "OK":
        confidence = confidence * gamma_data["confidence_mult"]

    if is_offlist:
        confidence = min(confidence, OFFLIST_CONFIDENCE_CAP)
    confidence = round(confidence, 1)

    # P2_2_SHADOW_REAL_AGES_V1 (Reis onayli, P2-2 Asama 1 -- "once golge
    # modda besle" talebi): CANLI confidence ile AYNI formul/AYNI agirliklar
    # (0.40/0.30/0.20/0.10), AYNI son-isleme adimlari (celiski penaltisi,
    # gamma carpani, offlist tavani) -- TEK FARK: radar_age_hours/
    # tickmill_age_hours icin varsayilan 0.0 yerine yukarida olculen
    # GERCEK dosya yaslari kullanilir. Bu deger HICBIR karari/esigi
    # ETKILEMEZ -- sadece asagida source_of_truth_shadow icinde CANLI
    # degerle KARSILASTIRMA icin tasinir. Olculemeyen yas icin (dosya
    # yoksa) mevcut parametre degeri (varsayilan 0.0) aynen kullanilir --
    # YENI bir varsayim UYDURULMAZ.
    _shadow_radar_age = (
        _radar_evidence_age_hours if _radar_evidence_age_hours is not None else radar_age_hours
    )
    _shadow_tickmill_age = (
        _tickmill_evidence_age_hours if _tickmill_evidence_age_hours is not None else tickmill_age_hours
    )
    confidence_shadow_real_ages = compute_confidence(
        cot_score, radar_score, tickmill_score, is_conflict, cot_age_hours,
        _shadow_radar_age, _shadow_tickmill_age, non_rep_confirms,
        cot_momentum=cot_momentum, trend_divergence_penalty=trend_penalty,
    )
    confidence_shadow_real_ages = confidence_shadow_real_ages * penalty
    if gamma_data["freshness"] == "OK":
        confidence_shadow_real_ages = confidence_shadow_real_ages * gamma_data["confidence_mult"]
    if is_offlist:
        confidence_shadow_real_ages = min(confidence_shadow_real_ages, OFFLIST_CONFIDENCE_CAP)
    confidence_shadow_real_ages = round(confidence_shadow_real_ages, 1)

    signal = classify_signal(final_score, confidence, trend_divergence=trend_divergence)
    signal_type, primary_source, validity_reason = classify_signal_type(weights)

    # MADDE23_HARD_GATE_V1 (Fail-Closed, 2. parca): COT verisi gercekten
    # sinyalin birincil kaynagiysa (signal_type == "cot_based") VE yasi
    # mevcut COT_MAX_DAYS esigini (168 saat) asiyorsa, confidence puanindan
    # BAGIMSIZ olarak BEKLE'ye zorla. Reis'in acik onayiyla MEVCUT
    # COT_MAX_DAYS sabiti tekrar kullanildi, YENI bir esik UYDURULMADI.
    # Kapsam kasitli olarak signal_type=="cot_based" ile sinirlandi: COT
    # verisi hic olmayan (ornegin radar_based) bir urunde cot_age_hours
    # varsayilan olarak 999 donuyor -- bu COT'a hic dayanmayan sinyalleri
    # de BEKLE'ye kilitlemez, sadece COT'u birincil kaynak olarak kullanan
    # ama bayatlamis sinyalleri kilitler.
    status_tags = []

    # FAZ_C_10_KILIT_SEBEBI_V1 (Reis talebi, Faz C madde 10): "▬" (BEKLE) iken
    # hangi kuraldan kilitlendigi tek satirda (zaten var olan km_status_tags
    # rozet satirinda) gorunsun. YENI bir esik UYDURULMADI -- classify_
    # signal()'in KENDI ZATEN VAR OLAN uc temel BEKLE kosulu (dusuk guven /
    # HARD trend celiskisi / zayif skor), AYNI oncelik sirasiyla, burada
    # sadece bir TANI etiketi olarak tekrar okunuyor. Asagidaki hard-lock
    # bloklari (STALE_COT/HARD_LOCK/KOR_NOKTA/NET_ARITMETIK_CELISKI) kendi
    # etiketlerini ayrica eklemeye devam eder -- bu ikisi CAKISABILIR,
    # birbirini EZMEZ (ikisi de ayni status_tags listesine eklenir).
    if signal == "BEKLE":
        # CONFLICT_VETO_VS_DUSUK_GUVEN_AYRIMI_V1 (Reis onayli): trend_divergence
        # HARD oldugunda detect_trend_divergence() confidence'i carpan=0.0 ile
        # SIFIRLIYOR (bkz. yukaridaki trend_penalty), bu da "confidence <
        # CONFIDENCE_MIN" kosulunu HER ZAMAN once tetikleyip asil sebebi (fiyat/
        # trend celiskisi -- CONFLICT_VETO) "DUSUK_GUVEN" (eksik/bayat veri gibi
        # genel bir etiketin -- MISSING_DATA/STALE_FEED) ARKASINA GIZLIYORDU.
        # Sira degisti -- AYNI uc kosul, AYNI esikler, YENI bir esik/davranis
        # UYDURULMADI; sadece TREND_CELISKI_HARD artik ONCELIKLI kontrol ediliyor
        # ki ekranda/logda iki farkli kok sebep ayni etikete dusup birbirine
        # karismasin. BEKLE karari (classify_signal) DEGISMEDI.
        if trend_divergence == "HARD":
            status_tags.append("TREND_CELISKI_HARD")
        elif confidence < CONFIDENCE_MIN:
            status_tags.append("DUSUK_GUVEN")
        elif abs(final_score) < THRESHOLD_NORMAL:
            status_tags.append("ZAYIF_SKOR")

    cot_stale_hard = signal_type == "cot_based" and is_data_stale(cot_age_hours, COT_MAX_DAYS * 24)
    if cot_stale_hard:
        signal = "BEKLE"
        status_tags.append("STALE_COT")

    # MADDE23_HARD_LOCK_VARIANT_V1 (Fail-Closed, 2. parca, Reis onayli
    # 2026-12-19): COT verisi sinyalin birincil kaynagiysa (cot_based) VE
    # ayni urun+hafta icin bir ONCEKI yuklemeden FARKLI bir report_variant
    # (FUTURES_ONLY<->COMBINED) geldiyse (merkez_cot_loader.py'nin
    # isaretledigi variant_conflict), confidence puanindan BAGIMSIZ BEKLE'ye
    # kilitle. evidence_id semasi DEGISTIRILMEDI, YENI esik UYDURULMADI --
    # sadece var olan report_variant alani karsilastirildi.
    cot_variant_conflict = (signal_type == "cot_based"
                            and _cot_data_raw.get("variant_conflict", False))
    if cot_variant_conflict:
        signal = "BEKLE"
        status_tags.append("HARD_LOCK:TFF_COMBINED")

    # FAZ_A_3_KOR_NOKTA_LOCK_V1 (Reis onayli, Faz A madde 3 -- Post-Cutoff
    # Delta OI kor nokta kilidi): sources/cot_structural.py::metric_post_cutoff_oi()
    # ZATEN VAR OLAN POST_CUTOFF_OI_ALERT_PCT (%5) esigini kullanir -- burada
    # YENI bir yuzde/esik UYDURULMADI. Gunluk OI koprusu (sources/cme_oi_loader.py)
    # bu urun icin veri vermiyorsa (UNKNOWN) veya rollover devam ediyorsa
    # (band="ROLLOVER") hicbir sey degismez -- fail-closed sessiz gecis.
    # Mikro-proxy urunlerde (MGC/MES/MNQ/MCL) gunluk OI koprusu parent
    # sembolden okunur (cme_oi_loader'in kendi alias listesi mikrolari
    # tanimiyor, ayni mantik P2_PROXY_BADGE_V1'deki parent_symbol ile).
    cot_kor_nokta = False
    if signal_type == "cot_based" and not cot_stale_hard and not cot_variant_conflict:
        try:
            from sources.cme_oi_loader import get_latest_oi, is_rollover_in_progress
            from sources.cot_structural import metric_post_cutoff_oi
            _oi_symbol = _cot_data_raw.get("parent_symbol") or product
            _cutoff_oi = _cot_data_raw.get("open_interest")
            _daily = get_latest_oi(_oi_symbol)
            if _cutoff_oi is not None and _daily and _daily.get("oi") is not None:
                _rollover = is_rollover_in_progress(_oi_symbol)
                _pc = metric_post_cutoff_oi(_cutoff_oi, _daily.get("oi"), _rollover)
                cot_kor_nokta = _pc.get("band") == "KOR_NOKTA_UYARISI"
        except Exception:
            cot_kor_nokta = False
    if cot_kor_nokta:
        signal = "BEKLE"
        status_tags.append("KOR_NOKTA")

    # FAZ_B_5_NET_ARITMETIK_CELISKI_V1 (Reis onayli, Faz B madde 5 -- "Metin-veri
    # tutarliligi": alt ozet cumleleri ham ΔL/ΔS/ΔNet isaretleriyle
    # celismeyecek, celiskide uyar/kilitle). YENI bir esik UYDURULMADI --
    # sources/cot_interpreter.py::interpret() ZATEN hesapladigi isaret
    # celiskisi (net alani ile ham Long-Short degisiminin ters isaretli
    # olmasi) burada ayni STALE_COT/HARD_LOCK/KOR_NOKTA kaliptaki gibi
    # BEKLE'ye kilitleniyor -- mevcut hard-lock desenine ek bir kilit.
    cot_net_arithmetic_conflict = (signal_type == "cot_based"
                                   and not cot_stale_hard
                                   and not cot_variant_conflict
                                   and _cot_data_raw.get("net_arithmetic_conflict", False))
    if cot_net_arithmetic_conflict:
        signal = "BEKLE"
        status_tags.append("NET_ARITMETIK_CELISKI")

    # MADDE23_PARTIAL_EWMA_V1 (Fail-Closed, 3. parca): sinyal "cot_based"
    # olarak sunuluyor ama EWMAC trend verisi eksik/guvenilmezse
    # (trend_data["freshness"] != "OK"), bunu PARTIAL olarak isaretle --
    # sessizce "temiz" bir cot_based sinyalmis gibi gosterme. STALE_COT
    # zaten BEKLE'ye kilitlediyse ayrica PARTIAL eklemeye gerek yok.
    if (not cot_stale_hard and not cot_variant_conflict
            and signal_type == "cot_based" and trend_data["freshness"] != "OK"):
        status_tags.append("PARTIAL:EWMA")

    now = datetime.now(timezone.utc)
    if signal_type == "cot_based":
        expires = now + timedelta(days=COT_MAX_DAYS)
    elif signal_type == "radar_based":
        expires = now + timedelta(hours=RADAR_TTL_HOURS)
    else:
        expires = min(now + timedelta(hours=RADAR_TTL_HOURS),
                      now + timedelta(days=COT_MAX_DAYS))

    return {
        "product": product,
        "signal": signal,
        "raw_score": round(raw_score, 4),
        # P2_5_NAMING_CLARITY_V1 (Reis onayli): "raw_score" ismi "ham"
        # (agirliksiz) cagristiriyor ama bu deger ZATEN compute_weighted_
        # score()'un agirlikli bilesen toplamidir (CTA-flow karismasindan
        # ONCEKI hali) -- gercek "ham" degerler asagidaki cot_score/
        # radar_score/tickmill_score/trend_score alanlaridir. Bu satir
        # YENI bir hesap degil, raw_score'un ayni degerine daha acik bir
        # takma ad -- mevcut "raw_score" okuyucularini KIRMAMAK icin
        # o alan silinmedi/degistirilmedi.
        "weighted_components_score": round(raw_score, 4),
        "final_score": round(final_score, 4),
        "confidence": confidence,
        "cot_score": round(cot_score, 4),
        "cot_momentum": cot_momentum,
        # P0_MIKRO_PROXY_PARENT_V1: mikro kontrat ana kontrattan COT proxy
        # aldiysa izlenebilirlik icin -- proxy degilse ikisi de None.
        "cot_parent_symbol": _cot_data_raw.get("parent_symbol"),
        "cot_proxy_source": _cot_data_raw.get("proxy_source"),
        "cot_spread_info": cot_spread_info,
        "radar_score": round(radar_score, 4),
        "tickmill_score": round(tickmill_score, 4),
        "trend_score": round(trend_score, 4),
        "trend_direction": trend_data["direction"],
        "trend_persistence": trend_data["persistence"],
        "trend_freshness": trend_data["freshness"],
        "trend_divergence": trend_divergence,
        "cta_flow_score": cta_flow_data["score"] if cta_flow_data["freshness"] == "OK" else None,
        "cta_flow_freshness": cta_flow_data["freshness"],
        "gamma_regime": gamma_data["regime"] if gamma_data["freshness"] == "OK" else None,
        "gamma_confidence_mult": gamma_data["confidence_mult"] if gamma_data["freshness"] == "OK" else 1.0,
        "gamma_levels": {"put_wall": gamma_data["put_wall"], "gamma_flip": gamma_data["gamma_flip"],
                         "call_wall": gamma_data["call_wall"]} if gamma_data["freshness"] == "OK" else None,
        "weights_used": weights,
        "is_conflict": is_conflict,
        "conflict_sources": conflict_sources,
        "signal_type": signal_type,
        "primary_source": primary_source,
        "validity_reason": validity_reason,
        "price_at_signal": price_at_signal,
        "atr_at_signal": atr_at_signal,
        "created_at": now.isoformat(),
        "expires_at": expires.isoformat(),
        "independent_evidence_count": 4 - (1 if is_conflict else 0) - (1 if trend_data["freshness"] != "OK" else 0),
        "source_ages": {"COT": cot_age_hours, "Radar": radar_age_hours,
                        "Tickmill": tickmill_age_hours, "Trend": trend_data["age_hours"]},
        "status_tags": status_tags,
        # ADIM0_CONTRACT_CHECK_V1 (Reis onayli): mevcut teshis alanlarinin
        # (reason_code, status_tags, variant_conflict, proxy bilgisi) TEK bir
        # objede toplanmis hali -- YENI bir hesap/skor YOK, hicbir mevcut
        # alan SILINMEDI/DEGISTIRILMEDI, sadece zaten hesaplanmis degerlere
        # tek bir yerden erismek isteyen gelecekteki okuyucular (ekran/rapor/
        # API) icin kolaylik. Eski okuyucular (status_tags, cot_parent_symbol,
        # vb. duz alanlar) AYNEN calismaya devam eder.
        "contract_check": {
            "reason_code": _cot_data_raw.get("reason_code"),
            "status_tags": status_tags,
            "variant_conflict": cot_variant_conflict,
            "proxy_source": _cot_data_raw.get("proxy_source"),
            "parent_symbol": _cot_data_raw.get("parent_symbol"),
        },
        # ADIM1_SHADOW_ENVELOPE_V1 (Reis onayli, "nasil olmasi gerekiyorsa
        # oyle yapalim" talimatiyla tasarlandi): bu alan HICBIR CANLI KARARI
        # ETKILEMEZ -- sadece karar aninda hangi COT kanitinin "dogru kaynak"
        # sayildigini KAYIT ALTINA alan, salt-gozlem/denetim amacli bir
        # zarf (envelope). YENI bir skor/esik/format UYDURULMADI; hepsi
        # zaten yukarida hesaplanmis degerlerin (published_at, proxy_source,
        # cot_age_hours, now) tekrar paketlenmis hali. P0-2'nin tam
        # evidence-version/snapshot_id mimarisi kurulana kadar hafif bir
        # koprudur -- o mimari kuruldugunda bu alan onun yerini alacak
        # sekilde GENISLETILEBILIR, simdilik degistirilmiyor.
        "source_of_truth_shadow": {
            "cot_evidence_published_at": _cot_data_raw.get("published_at"),
            "cot_age_hours_at_decision": cot_age_hours,
            "cot_proxy_source": _cot_data_raw.get("proxy_source"),
            "cot_parent_symbol": _cot_data_raw.get("parent_symbol"),
            # P0_2_SNAPSHOT_ID_READ_V1 (Reis onayli, dar kapsam): bu kararin
            # DAYANDIGI COT kaydinin TAM icerigini sonradan birebir geri
            # okumak icin kullanilacak anahtar (evidence_history.snapshot_id).
            # None ise ("SNAPSHOT_NOT_FOUND" veya hic COT verisi yoksa)
            # uydurma YAPILMAZ -- get_decision_provenance() bunu acikca
            # isaretler. Radar/Tickmill HENUZ versiyonlanmiyor (duz JSON
            # dosyalari, snapshot_id'leri YOK) -- bu KAPSAM DISI birakildi,
            # uydurma yerine acikca False ile isaretleniyor.
            "cot_snapshot_id": _cot_data_raw.get("cot_snapshot_id_used"),
            "radar_snapshot_versioned": False,
            "tickmill_snapshot_versioned": False,
            # P0_2_EVIDENCE_REFS_V1 (Reis onayli, Asama 1): Radar/Tickmill/Trend
            # icin de ayni "karar aninda neye dayandi" izini ekler. ONEMLI: burada
            # kaydedilen radar/tickmill yas degerleri SADECE bu denetim alaninda
            # kullanilir -- compute_confidence()'a giden radar_age_hours/
            # tickmill_age_hours parametreleri (varsayilan 0.0) KASITLI OLARAK
            # DEGISTIRILMEDI; bu P2-2 kapsaminda, Reis'in ayri onayiyla ele
            # alinacak. Burada YENI bir esik/karar UYDURULMADI, sadece zaten var
            # olan dosyalarin olcumu kaydediliyor.
            "radar_snapshot_file": "latest.json" if _radar_snapshot_path.exists() else None,
            "radar_evidence_age_hours_at_decision": (
                round(_radar_evidence_age_hours, 2) if _radar_evidence_age_hours is not None else None
            ),
            "tickmill_latest_file": _tickmill_latest_file,
            "tickmill_evidence_age_hours_at_decision": (
                round(_tickmill_evidence_age_hours, 2) if _tickmill_evidence_age_hours is not None else None
            ),
            "trend_freshness_at_decision": trend_data["freshness"],
            "trend_age_hours_at_decision": trend_data.get("age_hours"),
            # P2_2_SHADOW_REAL_AGES_V1 (Reis onayli): canli "confidence" ile
            # AYNI formul, SADECE radar/tickmill icin GERCEK yas kullanilarak
            # hesaplanan golge deger -- hicbir karari etkilemez, sadece
            # karsilastirma/degerlendirme icindir (P2-2).
            "confidence_shadow_real_ages": confidence_shadow_real_ages,
            "confidence_shadow_delta": round(confidence_shadow_real_ages - confidence, 1),
            "decision_created_at": now.isoformat(),
        },
    }


def calculate_and_log(product: str, **kwargs) -> Dict[str, Any]:
    sig = calculate_signal(product, **kwargs)
    sig["signal_id"] = global_signals_db.log_signal(sig)
    return sig


# ============================================================
# TEST
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("Signal Engine Test")
    print("=" * 60)
    for product in MAJOR_PRODUCTS:
        sig = calculate_signal(product)
        print(f"\n[{product}] {sig['signal']} | Guven %{sig['confidence']}")
        print(f"  Skor: {sig['final_score']:+.4f}")
        print(f"  COT: {sig['cot_score']:+.3f} | Radar: {sig['radar_score']:+.3f} | Tickmill: {sig['tickmill_score']:+.3f}")
        print(f"  Tip: {sig['signal_type']} | Validity: {sig['validity_reason']}")
        print(f"  Celiski: {sig['is_conflict']} {sig['conflict_sources']}")
    print("\n" + "=" * 60)
    print("TEST TAMAMLANDI")
    print("=" * 60)
def apply_wayne_handbook_rules(raw_asset_data: dict) -> dict:
    """
    Erhan'ın 'Kurumsal Akış ve Swing Ticaret Başucu El Kitabı' kurallarını uygular.
    """
    ticker = raw_asset_data.get("ticker", "UNKNOWN")
    asset_name = raw_asset_data.get("asset_name", ticker)
    
    raw_flow = raw_asset_data.get("net_flow_1w")
    if raw_flow is None:
        return {
            "ticker": ticker, "asset_name": asset_name, "direction": "INSUFFICIENT", "score": 0.0,
            "net_flow_1w": 0, "return_1w": 0, "oi_change": 0, "oi_corr": 0,
            "status_tags": ["⚠️ YETERSIZ VERI / OKUNAMADI"],
            "protocol_note": "Görselden veri okunamadı, işlem yapılmaz."
        }

    try:
        net_flow_1w = float(raw_flow)
        net_flow_4w = float(raw_asset_data.get("net_flow_4w") or 0.0)
        return_1w = float(raw_asset_data.get("return_1w") or 0.0)
        oi_change = float(raw_asset_data.get("oi_change") or 0.0)
        oi_corr = float(raw_asset_data.get("oi_corr") or 0.0)
    except (ValueError, TypeError):
        return {
            "ticker": ticker, "asset_name": asset_name, "direction": "INSUFFICIENT", "score": 0.0,
            "net_flow_1w": 0, "return_1w": 0, "oi_change": 0, "oi_corr": 0,
            "status_tags": ["⚠️ PARSE HATASI"], "protocol_note": "Hatalı veri formattı."
        }

    # 1. PATRON SÜTUN: 1w Net Flow
    # DUZELTME (2026-10-28, Reis'in onayiyla): esik 0.3 -> 0.5. El Kitabi'nin
    # kendi 1. bolumu -0.5/+0.5 arasini "nötr/zayif akis, kurumsal para henuz
    # kararsiz, acele etme" olarak tanimliyordu; eski 0.3 esigi bu bekleme
    # disiplinini bosa cikariyordu (kararsiz bolgede bile yon karari veriyordu).
    if net_flow_1w >= 0.5:
        direction = "BULLISH"
        score = min(1.0, net_flow_1w / 1.5)
    elif net_flow_1w <= -0.5:
        direction = "BEARISH"
        score = max(-1.0, net_flow_1w / 1.5)
    else:
        direction = "NEUTRAL"
        score = 0.0

    # 2. KURUMSAL BASKI / AŞIRI AKIŞ (|z| >= 1.0)
    is_extreme_flow = abs(net_flow_1w) >= 1.0

    # 3. DİVERJANS / DİP TUZAĞI (Fiyat eksi, Akış artı)
    is_dip_opportunity = (return_1w < 0.0) and (net_flow_1w >= 0.5)
    
    # 4. LİKİDİTE TEMİZLİĞİ / STOP HUNT (OI Change eksi)
    is_stop_hunt_warning = oi_change < 0.0

    # 5. GÜVEN DERECESİ VE MANİPÜLASYON (15/30 Eşikleri)
    abs_corr = abs(oi_corr)
    if abs_corr >= 30:
        confidence = "YÜKSEK (Teknik Seviyelere Saygılı)"
        is_manipulation_risk = False
    elif abs_corr < 15:
        confidence = "DÜŞÜK (Manipülasyon/Stop Avı)"
        is_manipulation_risk = True
    else:
        confidence = "ORTA"
        is_manipulation_risk = False

    # ROZETLER
    status_tags = []
    if is_dip_opportunity: status_tags.append("🔥 DİP TUZAĞI (ALIM FIRSATI)")
    if is_stop_hunt_warning: status_tags.append("⚠️ STOP HUNT / LİKİDİTE İĞNESİ BEKLENİYOR")
    if is_extreme_flow: status_tags.append("🌊 AŞIRI AKIŞ (TREND KARŞITI İŞLEM ALMA)")
    if is_manipulation_risk: status_tags.append("⚡ MANİPÜLASYON BÖLGESİ (GENİŞ STOP BIRAK)")

    return {
        "ticker": ticker, "asset_name": asset_name, "direction": direction, "score": score,
        "net_flow_1w": net_flow_1w, "net_flow_4w": net_flow_4w, "return_1w": return_1w,
        "oi_change": oi_change, "oi_corr": oi_corr, "is_dip_opportunity": is_dip_opportunity,
        "is_stop_hunt_warning": is_stop_hunt_warning, "confidence": confidence,
        "status_tags": status_tags,
        "protocol_note": "Pzt/Salı seans açılışını ve Stop Hunt iğnesini bekle. Bütün pozisyonları Cuma kapanışında kapat."
    }