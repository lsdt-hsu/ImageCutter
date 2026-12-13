from __future__ import annotations

import ctypes
import json
import locale
import os
import sys
from typing import Callable, Optional, Sequence

from src.constants import (
    DEFAULT_LANGUAGE,
    LANG_EN,
    LANG_JA,
    LANG_KO,
    LANG_ZH_CN,
    LANG_ZH_TW,
    LOCALES_DIR,
    PROJECT_ROOT,
    SETTINGS_FILE,
    SUPPORTED_LANGUAGES,
)

QT_TRANSLATION_CATALOGS: dict[str, tuple[str, ...]] = {
    LANG_ZH_TW: ("qt_zh_TW", "qtbase_zh_TW"),
    LANG_ZH_CN: ("qt_zh_CN", "qtbase_zh_CN"),
    LANG_EN: ("qt_en", "qtbase_en"),
    LANG_JA: ("qt_ja", "qtbase_ja"),
    LANG_KO: ("qt_ko", "qtbase_ko"),
}

_CATALOG_CACHE: dict[str, dict[str, str]] = {}
_CURRENT_LANGUAGE: str = DEFAULT_LANGUAGE


def normalize_language(lang: object) -> Optional[str]:
    """若 lang 為受支援語系代碼則回傳該代碼，否則回傳 None。"""
    if isinstance(lang, str) and lang in SUPPORTED_LANGUAGES:
        return lang
    return None


def match_language_tag(tag: object) -> Optional[str]:
    """將系統語系標籤（BCP-47 / POSIX / Windows Locale 名稱）對應至支援語系，不支援則回傳 None。"""
    if not isinstance(tag, str):
        return None
    cleaned = tag.strip()
    if not cleaned:
        return None

    # 剝離 POSIX 編碼與修飾符（例如 zh_TW.UTF-8@variant）
    base = cleaned.split(".", 1)[0].split("@", 1)[0].strip()
    if not base or base.upper() in ("C", "POSIX"):
        return None

    norm = base.replace("_", "-").lower()

    # 繁體中文（優先於簡體中文檢查）
    if (
        norm.startswith(("zh-hant", "zh-tw", "zh-hk", "zh-mo"))
        or "traditional" in norm
        or "taiwan" in norm
        or "hong kong" in norm
        or "macao" in norm
        or "macau" in norm
    ):
        return LANG_ZH_TW

    # 簡體中文（含裸 zh 與未歸為繁中的 zh-*）
    if (
        norm == "zh"
        or norm.startswith(("zh-hans", "zh-cn", "zh-sg", "zh-"))
        or "simplified" in norm
        or "chinese" in norm
        or "china" in norm
        or "singapore" in norm
    ):
        return LANG_ZH_CN

    if norm == "ja" or norm.startswith("ja-") or "japanese" in norm:
        return LANG_JA

    if norm == "ko" or norm.startswith("ko-") or "korean" in norm:
        return LANG_KO

    if norm == "en" or norm.startswith("en-") or "english" in norm:
        return LANG_EN

    return None


def _get_system_locale_candidates() -> list[str]:
    """依優先順序收集作業系統語系候選字串（不於頂層依賴 PyQt6）。"""
    candidates: list[str] = []

    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32
            lcid = kernel32.GetUserDefaultUILanguage()
            buf = ctypes.create_unicode_buffer(85)
            if lcid and kernel32.LCIDToLocaleName(lcid, buf, 85, 0) > 0 and buf.value:
                candidates.append(buf.value)
        except Exception:
            pass
        try:
            kernel32 = ctypes.windll.kernel32
            buf = ctypes.create_unicode_buffer(85)
            if kernel32.GetUserDefaultLocaleName(buf, 85) > 0 and buf.value:
                candidates.append(buf.value)
        except Exception:
            pass

    for env_key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(env_key, "").strip()
        if val and val.upper() not in ("C", "POSIX"):
            candidates.append(val)

    try:
        loc_name, _ = locale.getlocale()
        if loc_name and loc_name.upper() not in ("C", "POSIX"):
            candidates.append(loc_name)
    except Exception:
        pass

    if "PyQt6.QtCore" in sys.modules:
        try:
            from PyQt6.QtCore import QLocale

            for ui_lang in QLocale.system().uiLanguages():
                if ui_lang:
                    candidates.append(ui_lang)
        except Exception:
            pass

    return candidates


def detect_system_language(candidates: Sequence[str] | None = None) -> str:
    """自動偵測系統語系；若無支援的語系則預設回傳英文 (en)。"""
    tags = list(candidates) if candidates is not None else _get_system_locale_candidates()
    for tag in tags:
        matched = match_language_tag(tag)
        if matched is not None:
            return matched
    return DEFAULT_LANGUAGE


def _load_catalog(lang: str) -> dict[str, str]:
    cached = _CATALOG_CACHE.get(lang)
    if cached is not None:
        return cached

    path = os.path.join(LOCALES_DIR, f"{lang}.json")
    data: dict[str, str] = {}
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data = {
                    str(k): str(v)
                    for k, v in loaded.items()
                    if isinstance(k, str) and isinstance(v, str)
                }
        except Exception:
            data = {}

    _CATALOG_CACHE[lang] = data
    return data


def get_language() -> str:
    """取得目前作用中的語系代碼。"""
    return _CURRENT_LANGUAGE


def set_language(lang: str) -> str:
    """切換目前作用中的語系代碼（無效時回退至預設英文）。"""
    global _CURRENT_LANGUAGE
    resolved = normalize_language(lang) or DEFAULT_LANGUAGE
    _CURRENT_LANGUAGE = resolved
    return resolved


def t(key: str, **kwargs) -> str:
    """依目前語系取得翻譯字串，缺漏時回退至英文與 key 本身，並支援具名格式參數。"""
    catalog = _load_catalog(_CURRENT_LANGUAGE)
    text = catalog.get(key)
    if text is None and _CURRENT_LANGUAGE != DEFAULT_LANGUAGE:
        text = _load_catalog(DEFAULT_LANGUAGE).get(key)
    if text is None:
        text = key

    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text


def _resolve_settings_path(settings_path: str | None = None) -> str:
    if settings_path:
        return settings_path
    if os.path.isabs(SETTINGS_FILE):
        return SETTINGS_FILE
    return os.path.join(PROJECT_ROOT, SETTINGS_FILE)


def resolve_and_persist_language(
    settings_path: str | None = None,
    *,
    detect_fn: Callable[[], str] | None = None,
) -> str:
    """
    從 settings.json 讀取已儲存語系；若尚未設定或無效，則自動偵測系統語系（預設英文），
    立即將偵測結果寫回 settings.json，並設為目前作用語系。
    """
    target = _resolve_settings_path(settings_path)
    data: dict = {}
    if os.path.exists(target):
        try:
            with open(target, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}

    saved = normalize_language(data.get("language"))
    if saved is not None:
        return set_language(saved)

    detector = detect_fn or detect_system_language
    detected = normalize_language(detector()) or DEFAULT_LANGUAGE
    data["language"] = detected
    try:
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
    except Exception as exc:
        print(f"Error persisting detected language: {exc}")

    return set_language(detected)


def install_qt_translations(app, language: str | None = None) -> list:
    """載入並安裝對應語系的 Qt 內建翻譯檔，使色盤、標準按鈕與系統對話框同步顯示該語言。"""
    if app is None:
        return []

    from PyQt6.QtCore import QLibraryInfo, QLocale, QTranslator

    for prev in getattr(app, "_qt_translators", []):
        app.removeTranslator(prev)
        if hasattr(prev, "deleteLater"):
            prev.deleteLater()

    lang = normalize_language(language) or get_language()
    QLocale.setDefault(QLocale(lang))
    translations_dir = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)

    installed: list[QTranslator] = []
    for catalog in QT_TRANSLATION_CATALOGS.get(lang, QT_TRANSLATION_CATALOGS[DEFAULT_LANGUAGE]):
        translator = QTranslator(app)
        if translator.load(catalog, translations_dir):
            app.installTranslator(translator)
            installed.append(translator)
            break
        translator.deleteLater()

    app._qt_translators = installed
    return installed
