#!/bin/bash
set -eo pipefail

COLOR_GREEN=$(tput setaf 2)
COLOR_BLUE=$(tput setaf 4)
COLOR_RED=$(tput setaf 1)
COLOR_NC=$(tput sgr0)

cd "$(dirname "$0")/.."
source ./envs/.prod.env

# 백엔드는 True·1도 켜짐으로 읽지만 프론트는 소문자 true만 켜짐으로 읽어서, 한쪽만 켜지지 않게 여기서 막음
case "${DEMO_ENABLED-false}" in
  true | false) ;;
  *)
    echo "${COLOR_RED}envs/.prod.env의 DEMO_ENABLED는 소문자 true 또는 false로 적어 주세요.${COLOR_NC}"
    exit 1
    ;;
esac

# ---------- 도커 이미지 빌드 및 푸시 함수 ----------
build_and_push () {
  local docker_user=$1
  local docker_repo=$2
  local name=$3
  local tag=$4
  local dockerfile=$5
  local context=$6
  shift 6
  local build_args=("$@")  # 나머지 인자는 docker build에 그대로 넘김(프론트 --build-arg)
  local tag_base=""

  if [[ "$name" == "FastAPI" ]]; then
    tag_base="app"
  elif [[ "$name" == "Frontend" ]]; then
    tag_base="web"
  else
    tag_base="ai"
  fi
  echo "${COLOR_BLUE}${name} Docker Image Build Start.${COLOR_NC}"
  docker build --platform linux/amd64 "${build_args[@]}" -t ${docker_user}/${docker_repo}:${tag_base}-${tag} -f ${dockerfile} ${context}

  echo "${COLOR_BLUE}${name} Docker Image Push Start.${COLOR_NC}"
  docker push ${docker_user}/${docker_repo}:${tag_base}-${tag}

  echo "${COLOR_GREEN}${name} Done.${COLOR_NC}"
  echo ""
}

# ---------- Docker login Prompt ----------
echo "${COLOR_BLUE}도커 유저네임과 비밀번호(PAT)을 입력해주세요.${COLOR_NC}"
read -p "username: " docker_user
read -p "password: " docker_pw
echo ""


# ---------- Docker Login ----------
echo "${COLOR_BLUE}Docker login${COLOR_NC}"
if ! docker login -u ${docker_user} -p ${docker_pw} ; then
  echo "${COLOR_RED}도커 로그인에 실패했습니다. 도커 유저네임과 비밀번호를 확인해주세요.${COLOR_NC}"
fi
echo "${COLOR_GREEN}도커 로그인 성공!${COLOR_NC}"
echo ""

# ---------- Docker Repository Input Prompt ----------
echo "${COLOR_BLUE}도커 이미지를 업로드할 레포지토리 이름을 입력해주세요.${COLOR_NC}"
read -p "Docker Repository Name: " docker_repo
echo ""

# ---------- Select Prompt ----------
echo "${COLOR_BLUE}배포 전 빌드 & 푸시할 이미지를 선택하세요${COLOR_NC}"
echo "1) fastapi (cleanup·worker 포함)"
echo "2) frontend (nginx)"
read -p "선택 (여러 개는 띄어 쓰기, 예: 1 2): " selections
echo ""


# ---------- Docker Image Build & Push ----------
DEPLOY_SERVICES=()

for choice in $selections; do
  case $choice in
    1)
      echo "${COLOR_BLUE}FastAPI 앱의 배포 버젼을 입력하세요(ex. v1.0.0)${COLOR_NC}"
      read -p "FastAPI 앱 버젼: " fastapi_version
      build_and_push ${docker_user} ${docker_repo} "FastAPI" ${fastapi_version} "app/Dockerfile" "."
      DEPLOY_SERVICES+=("fastapi" "cleanup" "worker")
      ;;
    2)
      # 서버 compose가 .prod.env의 WEB_VERSION 태그를 받으므로 따로 묻지 않고 같은 값으로 빌드
      web_version="${WEB_VERSION:?envs/.prod.env에 WEB_VERSION을 넣어 주세요}"
      echo "${COLOR_BLUE}프론트 배포 버젼: ${web_version} (.prod.env의 WEB_VERSION)${COLOR_NC}"
      # Vite는 빌드 시점에 값이 들어감. 카카오 client_id는 REST API 키와 같은 값, 웹 푸시 공개키는 .prod.env의 VITE_VAPID_PUBLIC_KEY
      # 둘러보기 버튼은 백엔드와 같은 .prod.env의 DEMO_ENABLED로 켜고 끔(값이 바뀌면 프론트도 다시 빌드)
      build_and_push ${docker_user} ${docker_repo} "Frontend" ${web_version} "frontend/Dockerfile" "frontend" \
        --build-arg VITE_KAKAO_CLIENT_ID="${KAKAO_REST_API_KEY}" \
        --build-arg VITE_KAKAO_REDIRECT_URI="${KAKAO_REDIRECT_URI}" \
        --build-arg VITE_VAPID_PUBLIC_KEY="${VITE_VAPID_PUBLIC_KEY}" \
        --build-arg VITE_DEMO_ENABLED="${DEMO_ENABLED:-false}"
      DEPLOY_SERVICES+=("nginx")
      ;;
    *)
      echo "${COLOR_RED}잘못된 선택입니다: $choice${COLOR_NC}"
      exit 1
      ;;
  esac
done

echo "${COLOR_GREEN}모든 선택된 이미지 빌드 & 푸시 완료! 🎉${COLOR_NC}"
echo "${COLOR_BLUE}배포 대상 서비스: ${DEPLOY_SERVICES[*]}${COLOR_NC}"
echo ""

# ---------- SSH 접속 정보 입력 prompt ----------
echo "${COLOR_BLUE}EC2 인스턴스 생성시 발급받은 ssh key 파일의 파일명을 입력하세요.(ex. ai_health_key.pem)${COLOR_NC}"
read -p "SSH 키 파일명: " ssh_key_file
echo ""

echo "${COLOR_BLUE}EC2 인스턴스의 IP를 입력하세요.${COLOR_NC}"
read -p "EC2-IP: " ec2_ip
echo ""

echo "${COLOR_BLUE}배포중인 서버의 https 여부를 선택하세요.${COLOR_NC}"
echo "1) http 사용중"
echo "2) https 사용중"
read -p "선택(ex. 1): " is_https
echo ""

# ---------- EC2 내에 배포 준비 파일 복사  ----------
scp -i ~/.ssh/${ssh_key_file} envs/.prod.env ubuntu@${ec2_ip}:~/project/.env
scp -i ~/.ssh/${ssh_key_file} infra/docker/docker-compose.prod.yml ubuntu@${ec2_ip}:~/project/docker-compose.yml
if [[ "$is_https" == "1" ]] ; then
  # ---------- prod_http.conf 파일의 server_name 자동 수정 ----------
  sed -i '' "s/server_name .*/server_name ${ec2_ip};/g" infra/nginx/prod_http.conf
  scp -i ~/.ssh/${ssh_key_file} infra/nginx/prod_http.conf ubuntu@${ec2_ip}:~/project/nginx/default.conf
else
  echo "${COLOR_BLUE} 사용중인 도메인을 입력하세요. (ex. api.ozcoding.site)${COLOR_NC}"
  read -p "Domain: " domain
  # ---------- prod_https.conf 파일의 server_name, ssl_certificate 자동 수정 ----------
  sed -i '' "s/server_name .*/server_name ${domain};/g" infra/nginx/prod_https.conf
  sed -i '' "s|/etc/letsencrypt/live/[^/]*|/etc/letsencrypt/live/${domain}|g" infra/nginx/prod_https.conf
  scp -i ~/.ssh/${ssh_key_file} infra/nginx/prod_https.conf ubuntu@${ec2_ip}:~/project/nginx/default.conf
fi

# ---------- EC2 배포 자동화  ----------
echo "${COLOR_BLUE}EC2 인스턴스에 SSH 접속을 시도합니다.${COLOR_NC}"
chmod 400 ~/.ssh/${ssh_key_file}
ssh -i ~/.ssh/${ssh_key_file} ubuntu@${ec2_ip} \
  "DOCKER_USERNAME=${docker_user} \
   DOCKER_PAT=${docker_pw} \
   DEPLOY_SERVICES='${DEPLOY_SERVICES[*]}' \
   bash -s" << 'EOF'
  set -e
  cd project

  echo "Docker login"
  docker login -u "$DOCKER_USERNAME" -p "$DOCKER_PAT"

  echo "Deploying services: $DEPLOY_SERVICES"
  docker compose pull $DEPLOY_SERVICES
  docker compose up -d
  # exec가 heredoc 나머지 줄을 먹지 않게 표준 입력을 막음
  docker compose exec -T fastapi uv run --no-sync aerich upgrade < /dev/null
  docker compose exec -T fastapi uv run --no-sync python scripts/llm/register_prompts.py < /dev/null
  # 새로 복사한 nginx 설정(default.conf)을 적용. 컨테이너를 새로 띄우지 않은 배포에서도 반영되게
  docker compose exec -T nginx nginx -s reload < /dev/null

  docker image prune -af
EOF

echo "✅ Deployment finished."
