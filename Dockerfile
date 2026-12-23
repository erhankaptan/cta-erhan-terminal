# DUZELTME (2026-12-23, canli build hatasi -- "python:3.12-slim" taginin
# karsiladigi Debian surumu "trixie"ye gectiginde, Playwright'in
# "--with-deps" komutunun istedigi "ttf-ubuntu-font-family"/"ttf-unifont"
# apt paketleri trixie'de artik YOK (Debian yeniden adlandirdi/kaldirdi) --
# bu yuzden build "E: Package has no installation candidate" ile patliyordu.
# Yeni bir paket listesi UYDURMUYORUZ -- bunun yerine bir onceki stabil
# Debian surumune (bookworm, bu paket adlarinin hala gecerli oldugu surum)
# SABITLIYORUZ, playwright'in kendi --with-deps listesi degismeden calisir.
FROM python:3.12-slim-bookworm

WORKDIR /app

# git: GitHub'daki (erhankaptan/cta-erhan-terminal, public) taze data/*.json
# state'ini periyodik senkronize etmek icin (bkz. docker/entrypoint.sh --
# KOD DOSYALARINA DOKUNMUYOR, sadece data/ altindaki JSON'lari).
# tzdata: haftalik COT zamanlayicisi native Windows Task Scheduler'daki
# AYNI Europe/Paris (DST-farkinda) saatini kullanabilsin diye.
RUN apt-get update && apt-get install -y --no-install-recommends \
        git \
        tzdata \
    && rm -rf /var/lib/apt/lists/*

ENV TZ=Europe/Paris

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# EKLENEN (2026-12-18, "nitter artik calismiyor, kendi X oturumumla
# cekelim" cozumu -- Reis'nin talebi): Playwright + Chromium, X
# profillerini GIRIS YAPILMIS bir oturumla (scripts/x_session_login.py'nin
# urettigi storage_state dosyasiyla) headless taramak icin.
# PLAYWRIGHT_BROWSERS_PATH /app altinda olmali -- asagidaki chown adimi
# /app'i TUMUYLE ctaerhan kullanicisina veriyor, root'un varsayilan
# ~/.cache/ms-playwright konumu ctaerhan'dan erisilemez olurdu.
# --with-deps, Chromium'un calismasi icin gereken sistem kutuphanelerini
# kendisi kurar (apt erisimi gerektirir, henuz root iken calistiriliyor).
ENV PLAYWRIGHT_BROWSERS_PATH=/app/pw-browsers
RUN playwright install --with-deps chromium

COPY . .

RUN chmod +x docker/entrypoint.sh

# Non-root kullanici + data klasorune onceden sahiplik (named volume
# root:root olarak mount olup container'in yazmasini engelleyen bilinen
# Docker davranisi -- MERKEZ/ATLAS/GOZLEM'de de karsilasilan ayni bug,
# burada USER'dan ONCE mkdir+chown ile onden onleniyor).
RUN groupadd -g 1000 ctaerhan && \
    useradd -u 1000 -g ctaerhan -m -s /bin/bash ctaerhan && \
    mkdir -p /app/data /app/data_store /app/logs /app/data_sync /app/cot_unwind_bridge && \
    chown -R ctaerhan:ctaerhan /app

USER ctaerhan

ENTRYPOINT ["/app/docker/entrypoint.sh"]
