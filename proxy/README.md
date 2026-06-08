# 알리고 고정 IP 프록시 설정 가이드

Vercel은 나가는 IP가 계속 바뀌어서 알리고 IP 인증을 통과 못 합니다.
**고정 공인 IP를 가진 서버**에 이 프록시(`server.js`)를 올리고, **그 서버 IP 하나만** 알리고에 등록하면 끝납니다.

```
[CRM 브라우저] → [Vercel /api/sms] → [이 프록시(고정 IP)] → [알리고]
                                         └ 알리고는 이 IP만 봅니다 → 인증 통과
```

## 1) 고정 IP 서버 준비 (둘 중 하나)
- **Oracle Cloud 무료 VM** (Always Free, 고정 공인 IP 무료) — 비용 0원, 추천
- 또는 **월 $4~6 VPS** (Lightsail, Vultr, 가비아 등) — 고정 IP 포함

서버에 **Node.js 18 이상** 설치. (`node -v`로 확인)

## 2) 프록시 실행
`server.js`를 서버에 올린 뒤, 환경변수와 함께 실행합니다.

```bash
ALIGO_API_KEY=발급키 \
ALIGO_USER_ID=알리고아이디 \
ALIGO_SENDER=발신번호(숫자만) \
ALIGO_SENDERKEY=발신프로필키(알림톡용, 없으면 생략) \
ALIGO_TPL_CODE=템플릿코드(알림톡용, 없으면 생략) \
PROXY_TOKEN=직접정한긴비밀문자열 \
PORT=8080 \
node server.js
```

24시간 켜두려면 pm2 권장:
```bash
npm i -g pm2
pm2 start server.js --name aligo-proxy
pm2 save && pm2 startup
```

방화벽/보안그룹에서 **PORT(8080)** 인바운드를 열어주세요. HTTPS가 필요하면 Nginx + 도메인 + Let's Encrypt로 감싸는 것을 권장합니다(공인 IP만 써도 동작은 합니다).

## 3) 알리고에 이 서버 IP 등록
알리고 `https://smartsms.aligo.in/admin/api/auth.html` → **이 서버의 고정 공인 IP 하나만** 등록. (이제 안 바뀌므로 영구 작동)

## 4) Vercel에 프록시 주소·토큰 등록
Vercel → dev_budongsan → Settings → Environment Variables:
- `PROXY_URL` = `http://서버IP:8080` (HTTPS로 감쌌으면 `https://도메인`)
- `PROXY_TOKEN` = 위에서 정한 비밀문자열(서버와 동일하게)

→ **Redeploy**. 이제 Vercel 함수는 알리고를 직접 안 부르고 이 프록시로만 보냅니다.
(알리고 키들은 이제 Vercel이 아니라 **프록시 서버**에만 있어도 됩니다.)

## 동작 확인
- 프록시 살아있는지: 브라우저로 `http://서버IP:8080/health` → `{"ok":true}`
- CRM에서 문자발송/알림톡발송/템플릿 조회가 정상 통과되는지 확인.

## 보안
- `PROXY_TOKEN`이 일치해야만 프록시가 응답합니다(아무나 못 씀).
- 알리고 키는 프록시 서버 환경변수에만 두세요. 깃허브에 올리지 마세요.
