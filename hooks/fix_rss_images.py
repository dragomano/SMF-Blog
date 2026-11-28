import logging
import re
from pathlib import Path, PurePosixPath

log = logging.getLogger("mkdocs.hooks.fix_rss_images")

# mkdocs-rss-plugin (Guts/mkdocs-rss-plugin#319) формирует для постов блога ссылку
# на карточку вида assets/images/social/{категория}/{слаг}.png, хотя social-плагин
# Material сохраняет карточку в .../{категория}/{слаг}/index.png. Локально плагин
# файл по своему пути не находит и проверяет несуществующий URL на живом сайте —
# отсюда INFO-предупреждения «Remote image is not reachable» при каждой сборке.
# На Windows ссылка в фид попадает ещё и с обратными слэшами.
#
# Хук выполняется после on_post_build rss-плагина (хуки MkDocs подключаются
# последними) и правит готовые фиды: нормализует слэши, подставляет канонический
# путь карточки и проставляет фактический размер файла в length.

SOCIAL_DIR = "assets/images/social/"

ENCLOSURE_RE = re.compile(r"<enclosure\b[^>]*>")
URL_ATTR_RE = re.compile(r'url="([^"]*)"')
LENGTH_ATTR_RE = re.compile(r'length="([^"]*)"')


def fix_enclosure_url(url, site_url, site_dir):
    """Возвращает (исправленный url или None, размер карточки или None)."""
    fixed = url.replace("\\", "/")
    if SOCIAL_DIR not in fixed or not fixed.endswith(".png"):
        return None, None

    prefix = site_url if site_url and fixed.startswith(site_url) else None
    if prefix is None:
        # URL не привязан к site_dir — правим только слэши
        return (fixed if fixed != url else None), None

    rel = fixed[len(prefix):]
    parts = PurePosixPath(rel).parts
    if "social" not in parts:
        return None, None

    # карточки постов лежат на два уровня ниже social/ (категория/слаг),
    # для них Material использует путь .../{слаг}/index.png
    depth = len(parts) - parts.index("social") - 1
    with_index = rel[:-4] + "/index.png"
    candidates = [with_index] if depth >= 2 and parts[-1] != "index.png" else []
    candidates.append(rel)

    for cand in candidates:
        local = site_dir.joinpath(*cand.split("/"))
        if local.is_file():
            return prefix + cand, local.stat().st_size

    # локально карточки нет — ставим канонический путь, который появится
    # в site/ к концу текущей сборки
    if depth >= 2 and parts[-1] != "index.png":
        return prefix + with_index, None
    return None, None


def on_post_build(config):
    try:
        filenames = config.plugins["rss"].config.feeds_filenames
        feed_names = [filenames.rss_created, filenames.rss_updated]
    except (KeyError, AttributeError):
        feed_names = ["rss.xml", "rss-updated.xml"]

    site_url = (config.site_url or "").rstrip("/") + "/"
    site_dir = Path(config.site_dir)

    for name in feed_names:
        feed_path = site_dir / name
        if not feed_path.is_file():
            continue

        content = feed_path.read_text(encoding="utf-8")
        fixed_count = 0

        def fix_enclosure(match):
            nonlocal fixed_count
            element = match.group(0)
            url_match = URL_ATTR_RE.search(element)
            if not url_match:
                return element

            changed = False
            new_url, length = fix_enclosure_url(url_match.group(1), site_url, site_dir)
            if new_url is not None:
                element = element.replace(
                    f'url="{url_match.group(1)}"', f'url="{new_url}"', 1
                )
                changed = True

            if length is not None:
                length_match = LENGTH_ATTR_RE.search(element)
                if not length_match:
                    element = element.replace(" />", f' length="{length}" />', 1)
                    changed = True
                elif length_match.group(1) != str(length):
                    element = element.replace(
                        f'length="{length_match.group(1)}"',
                        f'length="{length}"',
                        1,
                    )
                    changed = True

            if changed:
                fixed_count += 1
            return element

        result = ENCLOSURE_RE.sub(fix_enclosure, content)
        if fixed_count:
            feed_path.write_text(result, encoding="utf-8")
            log.info(f"{name}: исправлено ссылок на превью: {fixed_count}")
