# 1. 빌드: React(Vite) 화면을 정적 파일(dist)로 만듭니다.
FROM node:22-alpine AS build
WORKDIR /web

# 의존성만 먼저 설치해서, 소스만 바뀌면 이 층은 캐시를 씁니다.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# Vite는 빌드 시점에 값이 코드에 들어가므로 이미지 빌드 때 넘깁니다(deployment.sh가 .prod.env 값으로 넘김).
# 카카오 client_id는 REST API 키와 같은 값이고, 브라우저 주소에 그대로 보이는 공개 값입니다.
ARG VITE_KAKAO_CLIENT_ID
ARG VITE_KAKAO_REDIRECT_URI
ARG VITE_VAPID_PUBLIC_KEY
# true면 로그인 화면에 [로그인 없이 둘러보기]를 보여 줌(REQ-USER-014). deployment.sh가 .prod.env의 DEMO_ENABLED를 넘김
ARG VITE_DEMO_ENABLED=false
ENV VITE_KAKAO_CLIENT_ID=$VITE_KAKAO_CLIENT_ID \
    VITE_KAKAO_REDIRECT_URI=$VITE_KAKAO_REDIRECT_URI \
    VITE_VAPID_PUBLIC_KEY=$VITE_VAPID_PUBLIC_KEY \
    VITE_DEMO_ENABLED=$VITE_DEMO_ENABLED \
    VITE_USE_MOCK=false
RUN npm run build

# 2. 서빙: nginx가 dist를 내보내고 /api/는 FastAPI로 넘깁니다.
# 설정 파일(default.conf)은 이미지에 넣지 않고 compose에서 붙입니다(http/https 설정을 서버에서 고르기 위함).
FROM nginx:1.27-alpine
COPY --from=build /web/dist /usr/share/nginx/html
