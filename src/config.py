# src/config.py
import os
from pathlib import Path
from typing import Dict, List, Any
import yaml
from dotenv import load_dotenv

# Muat variabel dari file .env di root proyek
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise ValueError("DATABASE_URL tidak ditemukan! Pastikan file .env sudah diisi dengan benar.")

CONFIG_PATH = BASE_DIR / "config" / "universes.yaml"


def load_yaml_config() -> Dict[str, Any]:
    """Membaca seluruh konfigurasi dari config/universes.yaml."""
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"File konfigurasi tidak ditemukan di: {CONFIG_PATH}")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_settings() -> Dict[str, Any]:
    """Mengambil parameter global (backfill years, lookback days, threshold anomali)."""
    config = load_yaml_config()
    return config.get("settings", {})


def get_active_universes(selected_universe: str = "all") -> Dict[str, Dict[str, Any]]:
    """
    Mengambil daftar universe yang aktif.
    Jika selected_universe == 'all', ambil semua yang active: true.
    Jika spesifik (mis. 'lq45'), ambil universe tersebut saja.
    """
    config = load_yaml_config()
    all_universes = config.get("universes", {})

    if selected_universe != "all":
        if selected_universe not in all_universes:
            raise ValueError(f"Universe '{selected_universe}' tidak ada di universes.yaml.")
        return {selected_universe: all_universes[selected_universe]}

    return {
        name: data
        for name, data in all_universes.items()
        if data.get("active", False)
    }


def get_unique_tickers(universes_dict: Dict[str, Dict[str, Any]]) -> List[str]:
    """Menggabungkan semua ticker dari universe terpilih tanpa duplikasi."""
    tickers = set()
    for data in universes_dict.values():
        tickers.update(data.get("tickers", []))
    return sorted(list(tickers))