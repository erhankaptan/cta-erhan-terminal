import os
import requests
import json
import re
import calendar
import time
import feedparser
from dotenv import load_dotenv
from google import genai
from google.genai import types
from core.signal_engine import apply_wayne_handbook_rules

# .env dosyasındaki gizli değişkenleri yükle
load_dotenv()

# API anahtarını .env dosyasından oku
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

if not GEMINI_API_KEY:
    print("HATA: GEMINI_API_KEY bulunamadi! Lutfen .env dosyasini kontrol edin.")
    exit(1)

client = genai.Client(api_key=GEMINI_API_KEY)

# DUZELTME (2026-12-18, Reis'in "o x hesaplari kesinlikle calismali"
# talimati): nitter.meowing.monster cokunce bu dosyadaki X cekimi
# TAMAMEN duruyordu (fallback yoktu). scripts/fetch_nitter.py'deki
# (bulut pipeline) AYNI 11 instance'lik fallback listesi buraya da
# eklendi -- yeni bir liste UYDURULMADI, zaten var olan/dogrulanmis
# liste tekrar kullanildi.
NITTER_INSTANCES = [
    "https://nitter.meowing.monster",
    "https://nitter.kareem.one",
    "https://nitter.miningtcup.me",
    "https://shitter.thepixora.com",
    "https://nitter.xitter.cc",
    "https://nitter.jaydenha.uk",
    "https://nitter.click",
    "https://x.n0g.xyz",
    "https://tw.eir-nya.gay",
    "https://nitter.poast.org",
    "https://nitter.privacydev.net",
]

def _nitter_rss_getir(kullanici_adi: str):
    """NITTER_INSTANCES listesini sirayla dener, ilk basarili olanin
    feed'ini VE kullanilan base_url'i dondurur (resim linkleri o
    instance'a gore relatif oldugu icin base_url asagida image
    indirirken de kullaniliyor). Hepsi basarisiz olursa Exception
    firlatir."""
    son_hata = None
    for base_url in NITTER_INSTANCES:
        try:
            url = f"{base_url}/{kullanici_adi}/rss"
            req = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
            if req.status_code != 200:
                son_hata = f"HTTP {req.status_code}"
                continue
            feed = feedparser.parse(req.text)
            if not feed.entries:
                son_hata = "RSS bos/entries yok"
                continue
            return feed, base_url
        except Exception as e:
            son_hata = str(e)
            continue
    raise Exception(f"Tum nitter instance'lari basarisiz ({kullanici_adi}): {son_hata}")

def download_image(image_url: str, base_url: str, save_path: str = "temp_table.jpg") -> str:
    """Nitter/X üzerindeki görsel linkini bilgisayara indirir."""
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
    if image_url.startswith("/"):
        image_url = base_url + image_url
        
    response = requests.get(image_url, headers=headers, stream=True)
    if response.status_code == 200:
        with open(save_path, 'wb') as f:
            for chunk in response.iter_content(1024):
                f.write(chunk)
        return save_path
    raise Exception(f"Resim indirilemedi, HTTP Hata Kodu: {response.status_code}")

def extract_and_process_wayne_image(image_url: str, base_url: str):
    """Resmi indirir, Gemini Vision ile okutur ve El Kitabı kurallarını çalıştırır."""
    local_image_path = download_image(image_url, base_url)
    
    with open(local_image_path, "rb") as f:
        image_bytes = f.read()

    prompt = """
    Sen bir finansal OCR uzmanısın. Ekstrakte edeceğin tablo Wayne Enterprise CTA akış panosudur.
    Resimdeki her bir satır için aşağıdaki alanları BİREBİR çıkar ve SADECE GEÇERLİ BİR JSON ARRAY döndür:
    [
      {
        "ticker": "CO1", "asset_name": "Brent Crude",
        "net_flow_1w": 1.1, (Okuyamazsan null ver)
        "net_flow_4w": 1.0,
        "return_1w": 4.9,
        "oi_change": 2.1,
        "oi_corr": 17
      }
    ]
    Ekstra hiçbir metin veya markdown ekleme, sadece saf JSON döndür.
    """

    print("🧠 Gemini tabloyu okuyor, lutfen bekleyin...")
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[
            types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg"),
            prompt
        ]
    )

    clean_json_str = response.text.replace("```json", "").replace("```", "").strip()
    raw_data_list = json.loads(clean_json_str)

    final_results = []
    for raw_item in raw_data_list:
        processed_item = apply_wayne_handbook_rules(raw_item)
        final_results.append(processed_item)

    os.makedirs("data", exist_ok=True)
    with open("data/latest_wayne_analysis.json", "w", encoding="utf-8") as f:
        json.dump({"data": final_results}, f, ensure_ascii=False, indent=2)

    print(f"✅ Tablo başarıyla okundu ve Panoya kaydedildi!")

_TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
_TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
_X_SESSION_EXPIRED_FLAG = os.path.join("data_store", "x_session_expired_alerted.flag")


def _telegram_uyari_gonder(mesaj: str):
    """DUZELTME (2026-12-18, Reis'in talebi): X oturumunun suresi dolunca
    sadece log'a degil Telegram'a da haber verir. TELEGRAM_BOT_TOKEN/
    TELEGRAM_CHAT_ID .env'de tanimli degilse FAIL-CLOSED -- sessizce
    atlamiyor, en azindan log'a aciklayici bir satir yaziyor, pipeline'i
    DURDURMUYOR."""
    if not _TELEGRAM_BOT_TOKEN or not _TELEGRAM_CHAT_ID:
        print(f"[UYARI-TELEGRAM-GONDERILEMEDI] {mesaj}  "
              f"(TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID .env'de tanimli degil, sadece bu log'a yazildi)")
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{_TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": _TELEGRAM_CHAT_ID, "text": mesaj},
            timeout=10,
        )
    except Exception as e:
        print(f"[TELEGRAM GONDERILEMEDI] {e}")


def _x_oturum_suresi_dolmus_uyarisi():
    """Ayni uyariyi her 30dk'da bir spam etmemek icin bir bayrak dosyasi
    kullanir (data_store/ -- kalici volume). Oturum yenilenip basarili
    bir cekim olunca bayrak otomatik temizlenir (asagidaki fonksiyon)."""
    os.makedirs("data_store", exist_ok=True)
    if os.path.exists(_X_SESSION_EXPIRED_FLAG):
        return
    _telegram_uyari_gonder(
        "\u26a0\ufe0f CTA ERHAN: X oturumunun suresi dolmus/gecersiz. "
        "Wayne/misterpuertas/juanjesusmontoy cekimi nitter fallback'ine dustu "
        "(o da buyuk ihtimalle calismiyor). Yenilemek icin: Cookie-Editor ile "
        "x.com cookie'lerini export et, scripts/x_cookies_to_session.py "
        "calistir, docker compose up -d."
    )
    with open(_X_SESSION_EXPIRED_FLAG, "w") as f:
        f.write(str(time.time()))


def _x_oturum_basarili_ise_bayragi_temizle():
    if os.path.exists(_X_SESSION_EXPIRED_FLAG):
        os.remove(_X_SESSION_EXPIRED_FLAG)


def _feed_getir(kullanici_adi: str):
    """DUZELTME (2026-12-18, Reis'in 'nitter calismiyor, kendi X oturumumla
    cekelim' talebi): ONCE giris yapilmis X oturumunu (varsa/gecerliyse)
    dener -- X artik giris yapilmamis isteklere (nitter dahil) neredeyse
    hic izin vermiyor. Oturum yok/gecersiz/basarisizsa nitter fallback
    listesine DUSMEYE DEVAM EDER (ucretsiz bonus deneme, garanti yok)."""
    try:
        from sources.x_session_scraper import fetch_profile_entries, session_var_tanimli
        if session_var_tanimli():
            feed = fetch_profile_entries(kullanici_adi)
            if feed.entries:
                _x_oturum_basarili_ise_bayragi_temizle()
                return feed, None
            print(f"[{kullanici_adi}] X oturum taramasi 0 tweet dondurdu, nitter'a dusuluyor.")
    except Exception as e:
        hata_metni = str(e)
        print(f"[{kullanici_adi}] X oturum taramasi basarisiz, nitter'a dusuluyor -> {hata_metni}")
        if "suresi dolmus" in hata_metni:
            _x_oturum_suresi_dolmus_uyarisi()
    return _nitter_rss_getir(kullanici_adi)


def x_verilerini_cek():
    kaynak_kullanicilari = ["wayneterprises", "misterpuertas", "juanjesusmontoy"]

    for isim in kaynak_kullanicilari:
        try:
            feed, base_url = _feed_getir(isim)

            if not feed.entries:
                print(f"[{isim}] RSS beslemesinde tweet bulunamadi.")
                continue

            if isim == "misterpuertas":
                # DUZELTME (2026-10-28, Reis'in "sadece Wayne degil, o uc
                # hesaptan gelen bilgiler de skora dahil olsun" talebi):
                # onceden burada sadece "resim var mi" kontrol edilip
                # GECILIYORDU, hicbir icerik islenmiyordu. Artik gercekten
                # isleniyor (bkz. sources/x_extra_accounts.py).
                from sources.x_extra_accounts import (
                    pick_latest_entry, process_misterpuertas_entry,
                    save_misterpuertas_analysis,
                )
                entry = pick_latest_entry(feed.entries, max_scan=20)
                if not entry:
                    print(f"[{isim}] Islenecek girdi bulunamadi.")
                    continue
                data = process_misterpuertas_entry(entry, base_url)
                if data:
                    save_misterpuertas_analysis(data)
                    print(f"[{isim}] CTA Flow senaryosu islendi -> {entry.get('title','')[:70]!r}")
                else:
                    print(f"[{isim}] Tweet islenemedi (veri cikarilamadi).")
                continue

            if isim == "juanjesusmontoy":
                from sources.x_extra_accounts import (
                    pick_latest_entry, process_montoya_entry,
                    save_montoya_analysis,
                )
                entry = pick_latest_entry(feed.entries, max_scan=20)
                if not entry:
                    print(f"[{isim}] Islenecek girdi bulunamadi.")
                    continue
                data = process_montoya_entry(entry, base_url)
                if data:
                    save_montoya_analysis(data)
                    print(f"[{isim}] SPX gamma raporu islendi -> {entry.get('title','')[:70]!r}")
                else:
                    print(f"[{isim}] Tweet islenemedi (veri cikarilamadi).")
                continue

            if isim != "wayneterprises":
                # (bilinmeyen/ileride eklenebilecek baska bir hesap icin
                # eski guvenli davranis: sadece resim kontrolu.)
                entry = feed.entries[0]
                summary = entry.get("summary", "")
                resim_linkleri = re.findall(r'<img src="([^"]+)"', summary)
                print(f"[{isim}] Son tweet okundu. Icinde resim var mi? {'EVET' if resim_linkleri else 'HAYIR'}")
                continue

            # DUZELTME (2026-10-27, Reis'in "6 saat once tweet atti hala
            # gorunmuyor" raporu sonrasi): GERCEK KOK SEBEP -- nitter RSS'i
            # girdileri yayin SAATINE gore degil, kendi ic sirasina gore
            # donduruyor (entries[0] en yeni OLMAYABILIR -- dogrulandi:
            # check_wayne_rss.py ciktisinda entries[0] saat 16:59, entries[1]
            # saat 17:17, entries[2] -- asil aradigimiz "CTA signal" tablosu --
            # saat 16:22'de ama 3. sirada). Simdi SADECE entries[0]'a degil,
            # ilk 20 girdiyi tarayip BASLIGINDA "cta signal" gecen VE gorseli
            # olan tweetler arasindan EN YENI YAYIN TARIHLI olani seciyoruz --
            # sira degil, gercek saat belirleyici.
            adaylar = []
            for entry in feed.entries[:20]:
                title = (entry.get("title") or "").lower()
                if "cta signal" not in title:
                    continue
                summary = entry.get("summary", "")
                resim_linkleri = re.findall(r'<img src="([^"]+)"', summary)
                if not resim_linkleri:
                    continue
                published_struct = entry.get("published_parsed")
                # time.struct_time'i karsilastirilabilir bir sayiya (epoch
                # saniyesi) ceviriyoruz -- None gelirse (nadir) 0 kullanilir,
                # boylece farkli tiplerin karsilastirilmasi (TypeError) riski
                # ortadan kalkar.
                epoch = calendar.timegm(published_struct) if published_struct else 0
                adaylar.append((epoch, entry.get("title", ""), resim_linkleri[0]))

            if not adaylar:
                print(f"[{isim}] Son 20 girdi arasinda gorselli 'CTA signal' tablosu bulunamadi "
                      f"-- muhtemelen henuz yeni bir tablo paylasilmamis.")
                continue

            adaylar.sort(key=lambda t: t[0], reverse=True)
            secilen_epoch, secilen_baslik, secilen_resim = adaylar[0]
            print(f"📸 {isim}: en yeni 'CTA signal' tablosu bulundu -> {secilen_baslik[:70]!r}. Isleniyor...")
            extract_and_process_wayne_image(secilen_resim, base_url)

        except Exception as e:
            print(f"HATA: {isim} -> {e}")

if __name__ == "__main__":
    print("Sistem baslatiliyor, X verileri kontrol ediliyor...")
    x_verilerini_cek()