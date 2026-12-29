"""웹 푸시 endpoint 허용 목록 (명세 7-G, REQ-NOTI-002, #331 리뷰). 담당: 설아

서버(워커)가 이 주소로 직접 요청을 보내므로, 브라우저 푸시 서버가 아닌 주소(내부망·메타데이터 서버 등)를
저장하거나 부르지 않게 막습니다(SSRF).
"""

import re
from urllib.parse import urlsplit

# 호스트가 정확히 같아야 하는 푸시 서버
PUSH_HOSTS = frozenset(
    {
        "fcm.googleapis.com",  # 크롬·삼성 인터넷 등 크로미움 계열
        "updates.push.services.mozilla.com",  # 파이어폭스
    }
)
# 이 도메인의 하위 호스트면 허용 (서버마다 앞 이름이 다름)
PUSH_HOST_SUFFIXES = (
    ".push.apple.com",  # 사파리·아이폰 홈 화면 앱 (web.push.apple.com 등)
    ".notify.windows.com",  # 엣지 (wns2-xxx.notify.windows.com)
)


# DNS 이름 한 칸: 영문 소문자·숫자·하이픈, 하이픈으로 시작·끝나지 않음. 백슬래시·%·빈 칸이 든 호스트를 막음(#366 리뷰)
HOST_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")


def is_allowed_push_endpoint(endpoint: str) -> bool:
    """https, 기본 포트, 사용자 정보 없음, 알려진 푸시 서버 호스트일 때만 True"""
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:  # 포트가 숫자가 아닌 경우 등
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or port not in (None, 443) or parts.username is not None or parts.password is not None:
        return False
    if not all(HOST_LABEL.fullmatch(label) for label in host.split(".")):
        return False
    return host in PUSH_HOSTS or host.endswith(PUSH_HOST_SUFFIXES)
