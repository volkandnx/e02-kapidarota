"""KapıdaRota (E02) Uygulama Başlatıcısı.

Kullanım:
    python run.py

Veritabanı yoksa sentetik Muğla Menteşe verisiyle otomatik oluşturur ve
http://127.0.0.1:8000 adresinde web uygulamasını başlatır.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data.seed_generator import generate_seed_database
from src.data.db import get_db_path


def main() -> None:
    db_path = get_db_path()
    if not db_path.exists():
        print("[KapıdaRota] Veritabanı bulunamadı, sentetik Muğla veri seti oluşturuluyor...")
        stats = generate_seed_database(db_path)
        print(f"[KapıdaRota] Veritabanı hazır: {stats}")

    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "127.0.0.1")
    print(f"[KapıdaRota] Sunucu başlatılıyor -> http://{host}:{port}")
    uvicorn.run("src.app:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
