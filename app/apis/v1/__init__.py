from fastapi import APIRouter

from app.apis.v1.admin_routers import admin_router
from app.apis.v1.auth_routers import auth_router
from app.apis.v1.chat_routers import chat_router
from app.apis.v1.daily_routine_routers import daily_routine_router
from app.apis.v1.dose_schedule_routers import dose_schedule_router
from app.apis.v1.drug_routers import drug_router
from app.apis.v1.feedback_routers import feedback_router
from app.apis.v1.garden_routers import garden_router
from app.apis.v1.guide_routers import guide_router
from app.apis.v1.home_routers import home_router
from app.apis.v1.intake_routers import intake_router
from app.apis.v1.notification_routers import notification_router
from app.apis.v1.partner_routers import partner_router
from app.apis.v1.point_routers import point_router, shop_router
from app.apis.v1.prescription_routers import prescription_router
from app.apis.v1.scan_routers import scan_router
from app.apis.v1.stat_routers import stat_router
from app.apis.v1.user_routers import user_router
from app.apis.v1.visit_question_routers import visit_question_router

v1_routers = APIRouter(prefix="/api/v1")

# 명세 3장 순서: 인증·회원(4장) → 복용 기록 → 홈·처방(5장) → 처방 등록·약 검색(6장) → 가이드·챗봇(7장) → 내 화단(7-A, 2차)
# → 만족도 평가(7-B, 2차) → 복약 통계(7-D, 3차) → 알림(7-G, 2차) → 포인트·꽃 상점(7-H, 2차)
v1_routers.include_router(auth_router)
v1_routers.include_router(user_router)
v1_routers.include_router(daily_routine_router)
v1_routers.include_router(dose_schedule_router)
v1_routers.include_router(intake_router)
v1_routers.include_router(home_router)
v1_routers.include_router(prescription_router)
v1_routers.include_router(scan_router)
v1_routers.include_router(drug_router)
v1_routers.include_router(guide_router)
v1_routers.include_router(chat_router)
v1_routers.include_router(garden_router)
v1_routers.include_router(feedback_router)
v1_routers.include_router(stat_router)
v1_routers.include_router(visit_question_router)
v1_routers.include_router(notification_router)
v1_routers.include_router(partner_router)
v1_routers.include_router(point_router)
v1_routers.include_router(shop_router)
v1_routers.include_router(admin_router)
