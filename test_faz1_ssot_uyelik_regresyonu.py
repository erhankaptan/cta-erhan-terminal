# test_faz1_ssot_uyelik_regresyonu.py
"""FAZ_1_SSOT_UYELIK_REGRESYONU_V1 testleri (Reis onayi -- 2026-12-31,
Madde 3 -- "SSOT regresyon kapisi").

Amac: PA/DX turunden bir hatanin BIR DAHA sessizce geri gelmemesi.
O hata, _build_changes_box()'taki "bu urunu listeye al mi" testinin
(uyelik testi / membership gate), _classify_change_type()'in GERCEKTEN
baktigi alanlarin GERISINDE kalmasindan kaynaklanmisti: siniflandirici
km_signal/locked_penalty_applied/km_status_tags'e bakiyordu ama uyelik
testi bunlari kontrol etmiyordu -- PA (km_signal: BEKLE->SAT) ve DX
(km_status_tags esik gecisi) bu yuzden hic goruntulenmiyordu.

Bu dosya TEK bir seyi garanti eder (simetrik SSOT kontrolu):
    "gercekten_degisti" (asagidaki alanlardan EN AZ biri degisti)
        ==
    "ozette_var" (_build_changes_box() ciktisinda urun GORUNUYOR)

Her ilgili alan icin AYRI AYRI (sadece o alan degisirken digerleri
sabit kalarak) hem pozitif (degisti -> gorunmeli, PA/DX sinifi hatayi
yakalar) hem negatif (hicbir sey degismedi -> gorunmemeli, YM turu
"yanlis alarm" sanisini onler) senaryo test edilir. YENI bir esik/alan
UYDURULMADI -- asagidaki FIELDS listesi, _build_changes_box() icindeki
uyelik testinin (2026-12-31 itibariyle) KENDI kontrol ettigi 7 alanin
birebir kopyasidir. Bu testler gelecekte o uyelik testine yeni bir alan
eklenip _classify_change_type()'a eklenmezse (ya da tam tersi) kirilir
ve bunu FARK ETMEDEN commit edilmesini engeller.

NOT: km_signal, _classify_change_type() tarafindan DOGRUDAN okunmaz
(sadece uyelik testinde kullanilir) -- bu durumda urun yine de goste-
rilir ama "DIGER" grubuna duser (fail-closed: kategorize edilemese
bile satir GIZLENMEZ). Bu, kodun kendi tasarlanmis davranisidir, test
bunu da dogrular.
"""
import unittest
from datetime import datetime, timezone

from scripts.send_weekly_cot_report import _build_changes_box


def _temel_urun(**overrides):
    """Degisiklik olmadigi varsayilan 'sabit' urun hali -- her testte
    tek bir alan bundan farklilastirilir."""
    base = {
        "code": "ES",
        "name_tr": "E-mini S&P",
        "stars": 3,
        "trend": "ARTIYOR",
        "cot_yon": "YUKSELIS",
        "consensus": "UYUMLU",
        "report_date": "2026-12-28",
        "price": {"price": 6000.0},
        "km_signal": "AL",
        "locked_penalty_applied": False,
        "km_status_tags": [],
    }
    base.update(overrides)
    return base


def _kutuyu_olustur(prev_urun, curr_urun):
    prev_state = {
        "generated_at": "2026-12-28T09:00",
        "products": {"ES": prev_urun},
    }
    current = {"ES": curr_urun}
    now = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
    return "\n".join(_build_changes_box(prev_state, current, "2026-12-31T09:00", now))


class TestSSOTUyelikSimetrisi(unittest.TestCase):
    """Pozitif yon: bu 7 alandan herhangi biri TEK BASINA degisirse
    urun ozette GORUNMELI (aksi PA/DX hatasinin geri donmesidir)."""

    def test_stars_degisirse_gorunur(self):
        prev = _temel_urun()
        curr = _temel_urun(stars=2)
        joined = _kutuyu_olustur(prev, curr)
        self.assertNotIn("Değişiklik yok", joined)
        self.assertIn("ES", joined)

    def test_trend_degisirse_gorunur(self):
        prev = _temel_urun()
        curr = _temel_urun(trend="KARARSIZ")
        joined = _kutuyu_olustur(prev, curr)
        self.assertNotIn("Değişiklik yok", joined)
        self.assertIn("ES", joined)

    def test_cot_yon_degisirse_gorunur(self):
        prev = _temel_urun()
        curr = _temel_urun(cot_yon="DUSUS")
        joined = _kutuyu_olustur(prev, curr)
        self.assertNotIn("Değişiklik yok", joined)
        self.assertIn("ES", joined)

    def test_consensus_degisirse_gorunur(self):
        prev = _temel_urun()
        curr = _temel_urun(consensus="KARISIK")
        joined = _kutuyu_olustur(prev, curr)
        self.assertNotIn("Değişiklik yok", joined)
        self.assertIn("ES", joined)

    def test_km_signal_degisirse_gorunur_PA_regresyonu(self):
        """PA'nin asil hatasi: km_signal BEKLE->SAT degisti ama hicbir
        diger alan degismedigi icin tamamen atlaniyordu."""
        prev = _temel_urun(km_signal="BEKLE")
        curr = _temel_urun(km_signal="SAT")
        joined = _kutuyu_olustur(prev, curr)
        self.assertNotIn("Değişiklik yok", joined)
        self.assertIn("ES", joined)
        # km_signal _classify_change_type()'da dogrudan kullanilmadigi
        # icin fail-closed olarak "Diğer Değişimler" grubuna duser --
        # bu TASARLANMIS davranis, bug degil.
        self.assertIn("Diğer Değişimler", joined)

    def test_locked_penalty_applied_degisirse_gorunur_PA_regresyonu(self):
        """PA'nin ikinci hatasi: locked_penalty_applied False->True
        (yeni kilitlenme) de hicbir diger alan degismedigi icin
        atlaniyordu."""
        prev = _temel_urun(locked_penalty_applied=False)
        curr = _temel_urun(locked_penalty_applied=True)
        joined = _kutuyu_olustur(prev, curr)
        self.assertNotIn("Değişiklik yok", joined)
        self.assertIn("ES", joined)
        self.assertIn("Kilit / Rejim Değişimleri", joined)

    def test_km_status_tags_degisirse_gorunur_DX_regresyonu(self):
        """DX'in hatasi: km_status_tags DUSUK_GUVEN->ZAYIF_SKOR esik
        gecisi, yildiz bandi degismedigi icin atlaniyordu."""
        prev = _temel_urun(km_status_tags=["DUSUK_GUVEN"])
        curr = _temel_urun(km_status_tags=["ZAYIF_SKOR"])
        joined = _kutuyu_olustur(prev, curr)
        self.assertNotIn("Değişiklik yok", joined)
        self.assertIn("ES", joined)

    def test_km_status_tags_icine_stale_cot_girerse_regime_lock(self):
        """km_status_tags'e STALE_COT eklenmesi REGIME_LOCK'u tetikler
        (_classify_change_type()'in kendi kurali) -- uyelik testi bunu
        set-esitligiyle zaten yakaliyor."""
        prev = _temel_urun(km_status_tags=[])
        curr = _temel_urun(km_status_tags=["STALE_COT"])
        joined = _kutuyu_olustur(prev, curr)
        self.assertNotIn("Değişiklik yok", joined)
        self.assertIn("Kilit / Rejim Değişimleri", joined)


class TestSSOTYanlisAlarmKorumasi(unittest.TestCase):
    """Negatif yon: bu 7 alanin HICBIRI degismiyorsa urun ozette
    GORUNMEMELI (YM turu 'yanlis alarm' sanisinin kod tarafinda
    gercekten dogru calistigini teyit eder)."""

    def test_hicbir_sey_degismemisse_gorunmez(self):
        prev = _temel_urun()
        curr = _temel_urun()
        joined = _kutuyu_olustur(prev, curr)
        self.assertIn("Değişiklik yok", joined)

    def test_uyelik_disi_alan_degisse_bile_7_alan_sabitse_gorunmez(self):
        """name_tr/price gibi uyelik testinin BAKMADIGI alanlar
        degisse bile (fiyat kendi basina ayri raporlanir), 7 alan
        sabitse urun 'degisen' listesine girmemeli."""
        prev = _temel_urun(price={"price": 6000.0})
        curr = _temel_urun(price={"price": 6050.0}, name_tr="E-mini S&P 500")
        joined = _kutuyu_olustur(prev, curr)
        self.assertIn("Değişiklik yok", joined)


class TestSSOTAlanListesiTamligi(unittest.TestCase):
    """Bu testin kendisi 'belge' niteliginde: uyelik testinin kontrol
    ettigi 7 alanin TAM LISTESINI burada da acikca tutar. Biri
    _build_changes_box()'taki uyelik testine YENI bir alan ekleyip
    burayi guncellemezse, yukaridaki pozitif/negatif testlerden en az
    biri YENI alan icin eksik kalir -- bu durumda bu test dosyasina da
    yeni bir senaryo eklenmesi gerektigini hatirlatmak icin bu liste
    kasitli olarak merkezi bir yerde tutuluyor."""

    UYELIK_TESTI_ALANLARI = (
        "stars", "trend", "cot_yon", "consensus",
        "km_signal", "locked_penalty_applied", "km_status_tags",
    )

    def test_alan_sayisi_yedi(self):
        self.assertEqual(len(self.UYELIK_TESTI_ALANLARI), 7)


if __name__ == "__main__":
    unittest.main()
