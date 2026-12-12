"""Optional image processing backends."""


class ReviewDependencyError(ImportError):
    """A measurement needs an optional dependency."""


def cv():
    try:
        import cv2
    except (ImportError, OSError) as exc:
        raise ReviewDependencyError("cv2 missing — install: python tools/review_env.py") from exc
    return cv2


def pillow():
    try:
        from PIL import Image
    except ImportError:
        return None
    return Image
