-- ============================================================
-- 매칭홈 부동산 CRM — Supabase(PostgreSQL) 스키마
-- 현재 앱은 브라우저 localStorage로 동작합니다. 여러 기기/직원이
-- 같은 데이터를 공유하려면 아래 스키마로 DB를 만들고 연동하세요.
-- 사용법: Supabase 프로젝트 > SQL Editor 에 붙여넣고 RUN.
-- (Supabase 프로젝트와 키는 법인박사님 계정에서 발급해야 합니다)
-- ============================================================

-- 사용자(중개사무소)별 데이터 분리를 위해 owner_id 사용
-- Supabase Auth(auth.users.id)와 연결합니다.

create extension if not exists "pgcrypto";

-- 1) 중개사무소 정보(설정)
create table if not exists agency (
  owner_id   uuid primary key references auth.users(id) on delete cascade,
  name       text,
  addr       text,
  regno      text,
  rep_name   text,           -- 대표 공인중개사
  phone      text,
  updated_at timestamptz default now()
);

-- 2) 매물
create table if not exists properties (
  id          bigint generated always as identity primary key,
  owner_id    uuid not null default auth.uid() references auth.users(id) on delete cascade,
  code        text,          -- 매물번호
  kind        text,          -- 부동산종류(아파트/상가/토지 등)
  deal_type   text check (deal_type in ('sale','jeonse','rent','invest')),  -- 거래구분
  status      smallint default 2,  -- 1접수 2광고중 3계약진행 5거래완료
  name        text not null, -- 단지·건물명
  area        text,          -- 법정동
  soje        text,          -- 소재지
  jibun       text,          -- 지번
  floor       text,          -- 해당층
  pyeong_type text,          -- 평형타입
  dong        text,          -- 동명칭
  size_m2     numeric,       -- 전용면적(㎡)
  supply_m2   numeric,       -- 공급면적(㎡)
  price       integer,       -- 매매가/전세가/보증금(만원)
  rent        integer,       -- 월세(만원)
  rooms       text,
  baths       text,
  mgmt        text,          -- 관리비
  heat        text,          -- 난방방식
  units       text,          -- 세대수
  build_year  text,
  builder     text,
  approve_date text,         -- 사용승인일
  zone        text,          -- 용도지역
  use_type    text,          -- 건축물용도
  parking     text,          -- 총주차대수
  biz_now     text,          -- 현재업종
  biz_rec     text,          -- 추천업종
  power       text,          -- 사용전력
  dir         text,          -- 방향
  move_date   text,          -- 입주가능일
  seller_phone text,         -- 매도자
  buyer_phone  text,         -- 매수자
  lessor_phone text,         -- 임대인
  lessee_phone text,         -- 임차인
  agent       text,          -- 중개사
  agent_phone text,          -- 전화번호
  mobile      text,          -- 핸드폰
  agent_id    text,          -- 아이디
  note        text,          -- 매물특징
  memo        text,          -- 비고
  open_date   text,          -- 매물공개일(매물등록일)
  created_at  timestamptz default now()
);

-- 3) 고객
create table if not exists customers (
  id          bigint generated always as identity primary key,
  owner_id    uuid not null default auth.uid() references auth.users(id) on delete cascade,
  name        text not null,
  phone       text,
  deal_type   text check (deal_type in ('sale','jeonse','rent','invest')),
  stage       smallint default 1,  -- 1신규문의 2현장안내 3계약검토 4계약 5사후관리
  area        text,          -- 희망지역
  budget_min  integer,       -- 예산하한(만원)
  budget_max  integer,       -- 예산상한(만원)
  size_m2     numeric,       -- 희망평형
  rent        integer,       -- 희망 월세 상한
  fund        text,          -- 자금 조달
  timeline    text,          -- 이동 기한
  inq_date    text,          -- 문의일
  move_date   text,          -- 입주희망일
  note        text,
  closed      boolean default false,  -- 안내종료
  history     jsonb default '[]'::jsonb,  -- 수정 히스토리
  created_at  timestamptz default now()
);

-- 4) 할일
create table if not exists tasks (
  id          bigint generated always as identity primary key,
  owner_id    uuid not null default auth.uid() references auth.users(id) on delete cascade,
  descr       text not null,  -- 내용
  due_date    text,           -- 마감일
  due_time    text,           -- 시간(10분 단위)
  cust_id     bigint references customers(id) on delete set null,
  phone       text,
  done        boolean default false,
  created_at  timestamptz default now()
);

-- 인덱스
create index if not exists idx_prop_owner on properties(owner_id);
create index if not exists idx_prop_deal  on properties(owner_id, deal_type);
create index if not exists idx_prop_kind  on properties(owner_id, kind);
create index if not exists idx_cust_owner on customers(owner_id);
create index if not exists idx_cust_phone on customers(owner_id, phone);
create index if not exists idx_task_owner on tasks(owner_id);

-- ============================================================
-- RLS(행 수준 보안): 본인 데이터만 읽고/쓰기
-- ============================================================
alter table agency     enable row level security;
alter table properties enable row level security;
alter table customers  enable row level security;
alter table tasks      enable row level security;

create policy "agency_self"     on agency     for all using (owner_id = auth.uid()) with check (owner_id = auth.uid());
create policy "properties_self" on properties for all using (owner_id = auth.uid()) with check (owner_id = auth.uid());
create policy "customers_self"  on customers  for all using (owner_id = auth.uid()) with check (owner_id = auth.uid());
create policy "tasks_self"      on tasks      for all using (owner_id = auth.uid()) with check (owner_id = auth.uid());

-- 끝. (앱 ↔ DB 연동 코드는 도메인 배포 + Supabase URL/anon key 입력 후 별도 작업)
