from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS "flower_types" (
    "id" BIGSERIAL NOT NULL PRIMARY KEY,
    "code" VARCHAR(30) NOT NULL UNIQUE,
    "name" VARCHAR(50) NOT NULL,
    "image_path" VARCHAR(500) NOT NULL,
    "is_default" BOOL NOT NULL DEFAULT False,
    "price_points" INT,
    "available_from" DATE,
    "available_to" DATE,
    "unlock_streak_days" INT,
    "size_cells" INT NOT NULL DEFAULT 1
);
COMMENT ON COLUMN "flower_types"."code" IS 'daisy / tulip / poinsettia / pine_bonsai ...';
COMMENT ON COLUMN "flower_types"."image_path" IS '꽃 SVG 경로 (프론트 public)';
COMMENT ON COLUMN "flower_types"."is_default" IS '기본 꽃 표시';
COMMENT ON COLUMN "flower_types"."price_points" IS '상점 가격. 기본 꽃은 NULL';
COMMENT ON COLUMN "flower_types"."available_from" IS '계절 한정 시작일';
COMMENT ON COLUMN "flower_types"."available_to" IS '계절 한정 종료일';
COMMENT ON COLUMN "flower_types"."unlock_streak_days" IS '해금 조건 (연속 기록 N일)';
COMMENT ON COLUMN "flower_types"."size_cells" IS '꾸미기 공간 칸 수 (소나무 분재 10칸)';
COMMENT ON TABLE "flower_types" IS '[2차] 꽃 종류·상점 상품 (ERD flower_types, MED-023, 명세 7-H). 행은 마이그레이션에서 넣습니다.';
        CREATE TABLE IF NOT EXISTS "garden_profiles" (
    "point_balance" INT NOT NULL DEFAULT 0,
    "updated_at" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "next_flower_type_id" BIGINT REFERENCES "flower_types" ("id") ON DELETE SET NULL,
    "user_id" BIGINT NOT NULL PRIMARY KEY REFERENCES "users" ("id") ON DELETE CASCADE
);
COMMENT ON COLUMN "garden_profiles"."point_balance" IS '현재 포인트. 꽃이 지면 받은 만큼 빼므로 음수일 수 있음';
COMMENT ON COLUMN "garden_profiles"."next_flower_type_id" IS '''다음에 키울 꽃''. NULL이면 기본 꽃';
COMMENT ON TABLE "garden_profiles" IS '[2차] 회원당 1행인 화단 값 (ERD garden_profiles). 포인트 잔액·다음에 키울 꽃(MED-022·023).';
        CREATE TABLE IF NOT EXISTS "user_items" (
    "id" BIGSERIAL NOT NULL PRIMARY KEY,
    "purchased_at" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "placed_month" VARCHAR(7),
    "slot_index" INT,
    "flower_type_id" BIGINT NOT NULL REFERENCES "flower_types" ("id") ON DELETE RESTRICT,
    "user_id" BIGINT NOT NULL REFERENCES "users" ("id") ON DELETE CASCADE,
    CONSTRAINT "uid_user_items_user_id_dab974" UNIQUE ("user_id", "flower_type_id")
);
COMMENT ON COLUMN "user_items"."placed_month" IS '특별 상품을 둔 화단 달. 꾸미기는 3차';
COMMENT ON COLUMN "user_items"."slot_index" IS '꾸미기 공간 위치. 꾸미기는 3차';
COMMENT ON TABLE "user_items" IS '[2차] 상점에서 산 씨앗·특별 상품 (ERD user_items, MED-023). 같은 상품은 한 번만.';
        CREATE TABLE IF NOT EXISTS "point_logs" (
    "id" BIGSERIAL NOT NULL PRIMARY KEY,
    "reason" VARCHAR(20) NOT NULL,
    "amount" INT NOT NULL,
    "balance_after" INT NOT NULL,
    "log_date" DATE NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "daily_flower_id" BIGINT REFERENCES "daily_flowers" ("id") ON DELETE SET NULL,
    "user_id" BIGINT NOT NULL REFERENCES "users" ("id") ON DELETE CASCADE,
    "user_item_id" BIGINT REFERENCES "user_items" ("id") ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS "idx_point_logs_user_id_49af7c" ON "point_logs" ("user_id", "created_at");
COMMENT ON COLUMN "point_logs"."reason" IS 'FLOWER_COMPLETE: flower_complete\nFLOWER_CANCEL: flower_cancel\nSTREAK_BONUS: streak_bonus\nSHOP_PURCHASE: shop_purchase\nDEMO_GRANT: demo_grant';
COMMENT ON COLUMN "point_logs"."amount" IS '+ 적립 / − 사용·취소';
COMMENT ON COLUMN "point_logs"."balance_after" IS '이 줄 뒤 잔액';
COMMENT ON COLUMN "point_logs"."log_date" IS '내역에 보일 날짜. 꽃은 그 꽃의 날, 구매·지급은 그때의 오늘';
COMMENT ON COLUMN "point_logs"."daily_flower_id" IS '꽃이 지워져도 내역은 남음';
COMMENT ON TABLE "point_logs" IS '[2차] 포인트 적립·사용 내역 (ERD point_logs, MED-022, 명세 7-H). 현금성 교환 없음(NFR-018).';
        COMMENT ON COLUMN "daily_flowers"."points_awarded" IS '[2차] 오늘 꽃 5P (MED-022). 지난 날짜 수정으로 피면 0';
        COMMENT ON COLUMN "daily_flowers"."flower_type_id" IS '[2차] 핀 꽃 종류 (MED-023). NULL = 기본 꽃';
        ALTER TABLE "daily_flowers" ADD CONSTRAINT "fk_daily_fl_flower_t_8d42692f" FOREIGN KEY ("flower_type_id") REFERENCES "flower_types" ("id") ON DELETE SET NULL;
        INSERT INTO "flower_types" ("code", "name", "image_path", "is_default", "price_points", "available_from", "available_to", "unlock_streak_days", "size_cells") VALUES
            ('daisy', '데이지', '/flowers/daisy.svg', TRUE, NULL, NULL, NULL, NULL, 1),
            ('tulip', '튤립', '/flowers/tulip.svg', FALSE, 100, NULL, NULL, NULL, 1),
            ('sunflower', '해바라기', '/flowers/sunflower.svg', FALSE, 200, NULL, NULL, NULL, 1),
            ('poinsettia', '포인세티아', '/flowers/poinsettia.svg', FALSE, 200, '2026-12-01', '2026-12-31', NULL, 1),
            ('pine_bonsai', '소나무 분재', '/flowers/pine_bonsai.svg', FALSE, 1000, NULL, NULL, 7, 10)
        ON CONFLICT ("code") DO NOTHING;"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        ALTER TABLE "daily_flowers" DROP CONSTRAINT IF EXISTS "fk_daily_fl_flower_t_8d42692f";
        COMMENT ON COLUMN "daily_flowers"."points_awarded" IS '[3차] 1차는 0';
        COMMENT ON COLUMN "daily_flowers"."flower_type_id" IS '[3차] 꽃 종류. 1차는 항상 NULL';
        DROP TABLE IF EXISTS "point_logs";
        DROP TABLE IF EXISTS "user_items";
        DROP TABLE IF EXISTS "garden_profiles";
        DROP TABLE IF EXISTS "flower_types";"""


MODELS_STATE = (
    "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"
    "BHm1IMpsnBh5jTZPkmkBoflkmbo7jJRLmD0QcY2NtnrTuBOexCY1rC1i3r5mJUNEBO1cV9"
    "KnERMYOfi1OtqrAJPIpTJ7mYLjqWAPgEiVN0F+48c/1KzgEwR5DGRmiuorilUl2HjBBP2u"
    "W4/aSvlusGvKUpfparVY4Xk/Tbn09k0kUqFO3ijqxO+MyV4tO9q4impWMeMqZlyuYEimmH"
    "HYO/vDSy9mk8tafG2fkaTbtfl4t1b9IohEkyL3nGyKKIHzSzZ9t28TVmpxc6KBgF9eQErR"
    "WpzWxA7mRJ/jRXTi4jcuVyT/16Z2pCLGWdrEBQ53ODNkILSDERKI8LwQiSrta9vBK7dIFw"
    "bHMJu0XfcA1JB6GnheILrmtZyigdG1Q1CdOnYWDBWF7RCb8SYgGggEYeDJiXs1wBkFv7Ah"
    "+UhtOlPvDQNRNpfupsp4Ldu5erIhMkMNbbmwBZTWEPO3ycetuqWsj5IXnxO67eL/gjMd5z"
    "CROuQ0HLX1L+5gfBQtd7XbjiOHcldhcOUGb8OV3bGjuxIssinZyq/YTOVXbG7wKzajfsVl"
    "rdnSMnlzvRaHGZzYi3uWmWeZhOjcf5girMpSVd6JDGWpKnu5spfLZy+/pqX31/8DyNdFSQ"
    "=="
)
