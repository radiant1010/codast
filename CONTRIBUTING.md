# 기여 안내 (Contributing)

CODAST에 관심을 가져 주셔서 감사합니다. 이슈 제보와 Pull Request를 환영합니다.

## 기본 규칙

작업 전 [AGENTS.md](AGENTS.md)와 [공통 개발 가이드](docs/development-guide.md)를 확인해 주세요.

- 기존 구조와 테스트를 존중하며 요청 범위에 맞는 작은 변경을 우선합니다.
- 개인 설정, 인증정보, 토큰, 실행 DB(`.sqlite`, `.env.sonar` 등)와 회사, 고객의 비공개 자료는 절대 커밋하지 않습니다.
- 테스트와 예시 문서에는 가상 데이터만 사용합니다.
- 설치 파일 산출물(`desktop/dist/`)은 커밋하지 않습니다.

## 로컬 검증

PR을 올리기 전에 아래 테스트를 통과하는지 확인해 주세요.

```powershell
# Python 테스트
uv run python -m pytest -q

# 데스크톱 앱 테스트
npm --prefix desktop test
```

로컬 SonarQube가 구성된 환경에서는 전체 품질 검사를 실행할 수 있습니다.

```powershell
uv run --locked --env-file .env.sonar python quality_check.py
```

## Pull Request 작성

- 변경 목적, 핵심 수정 사항과 실제 실행한 테스트 결과를 PR 본문에 적어 주세요.
- 실행하지 못한 환경이나 미검증 범위가 있으면 함께 명시해 주세요.
