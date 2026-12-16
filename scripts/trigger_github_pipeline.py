# -*- coding: utf-8 -*-
"""
CTA ERHAN -- GitHub Actions pipeline'ini DISARIDAN (kendi Docker'imizdan)
tetikleyen kucuk yardimci script.

KOK NEDEN (2026-11-18, Reis'in "CTA ERHAN raporlari arasinda 4-11 saat
fark var, saatlik degil" bulgusu): fetch.yml workflow'u `cron: '0 * * *
*'` ile saat basi calisacak sekilde ayarli, VE GitHub'in kendi loglarinda
TUM calistirmalar basarili (conclusion=success) -- yani pipeline'in
KENDISI/kodu bozuk degil. Sorun, GitHub Actions'in `schedule` tetikleyi-
cisinin "best effort" olmasi ve ozellikle TAM SAAT BASINDA (herkesin ayni
anda tetiklendigi an) sik sik GECIKTIRILMESI/ATLANMASI -- bu GitHub'in
kendi dokumantasyonunda acikca yazan, bilinen bir davranis.

COZUM: Saatlik tetiklemeyi GitHub'in ic zamanlayicisina birakmak yerine,
zaten 7/24 acik olan bu bilgisayardan (diger tum OTUKEN terminalleriyle
AYNI Docker altyapisi), GitHub'in `workflow_dispatch` API'sini DOGRUDAN
cagiriyoruz -- bu bir "manuel tetikleme" sayildigi icin schedule
kuyruguna hic girmiyor, API cagrisi basarili olunca GitHub ANINDA
calistirmaya baslar.

fetch.yml'deki `schedule:` satirina DOKUNULMADI -- o hala orada, yedek/
ek bir sans olarak kalabilir (zarasiz, en kotu ihtimalle nadiren
UstUste binen bir calistirma olur, GitHub bunu kendi kuyruklama/queue
davranisiyla zaten tolere eder).
"""
from __future__ import annotations

import os
import sys

import requests

REPO_OWNER = "erhankaptan"
REPO_NAME = "cta-erhan-terminal"
WORKFLOW_FILE = "fetch.yml"
REF = "main"


def main() -> int:
    token = os.environ.get("CTA_ERHAN_GITHUB_TOKEN", "").strip()
    if not token:
        print(
            "[CTA_ERHAN][GITHUB_TRIGGER] HATA: CTA_ERHAN_GITHUB_TOKEN tanimli degil "
            "(.env'e eklenmeli -- GitHub'da bu repo icin 'Actions: Read and write' "
            "izinli bir fine-grained personal access token olusturulup oraya yazilmali)."
        )
        return 1

    url = (
        f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}"
        f"/actions/workflows/{WORKFLOW_FILE}/dispatches"
    )
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    # DUZELTME (2026-11-27, Reis'in "CTA ERHAN RAPORU saatte bir geliyor,
    # 3 sabit saatte gelmesi gerekiyordu" bulgusu uzerine -- KOK SEBEP):
    # bu script'in attigi HER workflow_dispatch cagrisi, send_report.py
    # tarafindan "Reis az once GitHub arayuzunden elle 'Run workflow'a
    # bastı" sanilip saat penceresi + ayni-slot-tekrar kontrolu TAMAMEN
    # atlaniyordu -- bu yuzden bu script'in her saat (gun/saat farketmeksizin,
    # 7/24) attigi otomatik cagri, GERCEK bir rapor mailini KOSULSUZ
    # gonderiyordu. Duzeltme: cagriya "trigger_source=docker_auto" INPUT'u
    # eklendi (fetch.yml bunu TRIGGER_SOURCE ortam degiskenine aktaracak,
    # send_report.py de SADECE bu deger BOSSA/yoksa "gercek manuel
    # tetikleme" sayacak -- bkz. o dosyadaki ayni tarihli duzeltme notu).
    # Boylece Reis'in GitHub arayuzunden elle calistirmasi (bu input'u
    # GONDERMEZ) hala kosulsuz/aninda calisir, SADECE bu otomatik dongu
    # normal 3-slot/gun kurallarina tabi olur.
    try:
        resp = requests.post(
            url, headers=headers,
            json={"ref": REF, "inputs": {"trigger_source": "docker_auto"}},
            timeout=20,
        )
    except requests.RequestException as e:
        print(f"[CTA_ERHAN][GITHUB_TRIGGER] HATA: istek gonderilemedi -- {e}")
        return 1

    # GitHub basarili workflow_dispatch'te 204 No Content doner (govde yok).
    if resp.status_code == 204:
        print(
            f"[CTA_ERHAN][GITHUB_TRIGGER] BASARILI -- {REPO_OWNER}/{REPO_NAME} "
            f"'{WORKFLOW_FILE}' calistirmasi tetiklendi (ref={REF})."
        )
        return 0

    print(
        f"[CTA_ERHAN][GITHUB_TRIGGER] HATA -- beklenmeyen durum kodu {resp.status_code}: "
        f"{resp.text[:500]}"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
