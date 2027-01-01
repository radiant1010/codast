# CODAST

로컬에서 문서와 프롬프트의 개인정보를 통제하면서 **Codex, Claude Code, Antigravity**를 사람 승인 기반으로 연결하는 로컬 개발 작업실입니다.

외부 AI CLI로 넘어가기 전 첨부 문서와 입력 텍스트를 이 PC에서 먼저 마스킹하고, 여러 AI의 작업 결과를 버전별로 비교하고 승인한 뒤 다음 단계로 전달합니다.

![CODAST 채팅 작업실 예시](docs/images/workspace-chat.png)

## 핵심 기능 요약

| 영역 | 주요 내용 |
| --- | --- |
| 로컬 프롬프트 보안 통제 | 외부 전송 전 로컬 텍스트 파싱, 오프라인 OCR 픽셀 마스킹, 직접 입력 개인정보 사전 확인과 개인 키 차단 |
| 멀티 AI 작업 연결 | Codex, Claude Code, Antigravity를 한 프로젝트에서 전환하고 승인한 결과 버전만 다음 단계로 인계 |
| 승인 경계와 복구 | 산출물 문서함 버전 비교(Diff), 완료 조건 확인 기반 종료, 재접속 복구와 비정상 종료 프로세스 정리 |
| 비침습 격리 실행 | 개인 전역 설정이나 대상 저장소의 MCP 구성을 덮어쓰지 않고 실행 시점에만 필요한 설정을 전달 |

## 주요 기능

### 1. 로컬 프롬프트 보안 통제

- **파일별 첨부 방식 선택**: TXT, MD, CSV, XLSX, DOCX, PPTX, PDF에 대해 **텍스트 변환(보호)** 또는 **원본 파일** 첨부를 파일마다 선택할 수 있습니다.
- **오프라인 OCR 픽셀 마스킹**: Office 내장 이미지와 스캔, 이미지, 복잡 레이아웃 PDF 페이지는 로컬 오프라인 OCR로 판독해 민감정보를 검은 사각형과 라벨로 가린 PNG로 변환합니다. 처리 중 네트워크를 쓰지 않으며, 실패 시 원본 이미지로 대체하지 않습니다.
- **마스킹 정책과 개인 키 차단**: **완전 변경**(프로젝트 내 일관 해시 라벨 `[인물_01]`, `[전화_01]` 등)과 **일부 마스킹**(`홍*동`, `010-****-5678`, `900101-1******` 등)을 지원하며, 인증용 개인 키는 전송을 차단합니다.
- **직접 입력 사전 확인**: 채팅, 목표 작업, 워크플로에 직접 입력한 텍스트도 전송 전에 검사해 **가려서 보내기**, **그대로 보내기**, **고치기** 중 선택하게 합니다.

![로컬 OCR 픽셀 마스킹 전후 비교 예시](docs/images/ocr-masking-compare.png)

### 2. 사람 승인 중심 멀티 AI 오케스트레이션

- **구독 CLI 연결**: Claude Code, Codex CLI, Antigravity CLI의 설치와 로그인 상태를 카드로 확인하며, 하나만 연결해도 바로 사용할 수 있습니다.
- **순차, 병렬 워크플로**: 순차 작업은 사람이 승인한 결과 버전만 다음 단계에 넘기고, 병렬 작업은 공통 승인 입력을 기준으로 설계와 테스트케이스를 독립 세션에서 동시에 작성합니다.
- **문서함과 실행 통제**: 산출물 버전별 Diff 비교, 프로젝트별 실행 시간 제한과 취소, 중단된 작업의 보류와 재개를 지원합니다.

![멀티 AI 워크플로 스튜디오 예시](docs/images/workflow-studio.png)

### 3. 로컬 개발 작업실

- **Windows 데스크톱 앱과 웹 UI**: 전용 Electron 창 또는 브라우저(`http://127.0.0.1:8765`)에서 실행하며 4종 테마, 코드 뷰어, IDE 연동을 제공합니다.
- **대화 통합 검색**: CODAST 대화와 같은 프로젝트 경로의 Codex, Claude 세션을 로컬 SQLite 색인으로 본문 검색합니다.
- **선택형 도구 안내**: 플러그인과 MCP를 자동으로 설치하지 않으며, 필요한 도구만 골라 사용하는 CLI에 직접 연결하도록 안내합니다.

## 설치와 실행

### Windows 설치 파일 (권장)

[Releases](https://github.com/radiant1010/codast/releases)에서 `CODAST-Setup-버전.exe`를 내려받아 실행합니다. 관리자 권한, Git, Python, Node.js 없이 설치되며 첫 실행 시 uv, Python, 패키지와 한글 OCR 모델을 자동으로 준비합니다.

- **보안 경고**: 코드 서명이 없어 `Windows의 PC 보호` 화면이 나오면 **추가 정보**, **실행**으로 진행합니다. 파일 무결성은 `Get-FileHash .\CODAST-Setup-버전.exe` 결과와 릴리스의 SHA-256 값을 비교해 확인할 수 있습니다.
- **데이터 저장 위치**: 프로젝트와 대화 기록은 `%LOCALAPPDATA%\CODAST\workspaces`, 창 상태와 로그는 `%APPDATA%\CODAST`에 보관합니다.
- **업데이트와 제거**: 새 설치 파일을 실행하면 기존 기록을 유지한 채 앱만 업데이트합니다. Windows **앱**에서 제거해도 기록은 남으며, 완전 삭제 시 위 두 폴더를 직접 삭제합니다.

### 저장소에서 실행

| 작업 | Windows | Linux, macOS (미검증) |
| --- | --- | --- |
| 웹 서버 시작 | `.\codast.cmd start` | `sh ./codast.sh start` |
| 데스크톱 앱 실행 | `.\codast.cmd desktop` | 지원하지 않음 |
| 실행 환경만 준비 | `.\codast.cmd init` | `sh ./codast.sh init` |
| Python 테스트 | `.\codast.cmd test` | `sh ./codast.sh test` |

> 데스크톱 앱을 저장소에서 실행하거나 빌드할 때는 Node.js 22.12 이상이 필요합니다. 기본 포트는 `8765`이며 `CODAST_PORT` 환경변수로 변경할 수 있습니다.

### AI CLI 준비

CODAST는 CLI를 자동 설치하거나 인증정보를 저장하지 않습니다. 실제 AI 실행을 위해 사용할 CLI를 설치하고 로그인하세요.

- Claude Code: `irm https://claude.ai/install.ps1 | iex`
- Codex CLI: `irm https://chatgpt.com/codex/install.ps1 | iex`
- Antigravity CLI: `irm https://antigravity.google/cli/install.ps1 | iex`

## 개발과 검증

```powershell
# Python, 데스크톱 앱 단위 테스트
uv run python -m pytest -q
npm --prefix desktop test

# 전체 품질 검사 (Python 95% 분기 커버리지, Node 테스트, 로컬 SonarQube Quality Gate)
uv run --locked --env-file .env.sonar python quality_check.py

# 푸시 전 자동 검사 훅 활성화
git config --local core.hooksPath .githooks

# Windows 설치 파일 로컬 빌드 (desktop/dist 생성)
npm --prefix desktop ci
npm --prefix desktop run installer
```

- 개발 규칙과 작업 요청 형식은 [AGENTS.md](AGENTS.md), [공통 개발 가이드](docs/development-guide.md), [작업 지시서 예시](docs/task-request-example.md)를 참고하세요.
- 릴리스 시 `desktop/package.json` 버전과 태그(예: `v0.1.0`)를 맞춰 푸시하면 GitHub Actions가 초안 릴리스에 설치 파일을 업로드합니다.

## 현재 제한 사항

- 현재 Windows 환경을 기준으로 지원하며, Linux와 macOS 실행기 및 스마트 앱 컨트롤 환경은 아직 검증하지 않았습니다.
- Antigravity CLI 연동은 공식 CLI 문서를 기준으로 구현했으며, 실기 실행 검증은 추후 진행 예정입니다.
- HWP는 지원하지 않으며, 문서 내 차트와 도형은 텍스트 변환에서 제외되어 위치만 안내합니다(PDF로 변환해 첨부 권장).
- 로컬 PC 실행을 전제로 하며 PC나 CODAST 종료 중에는 작업을 수행하지 않습니다.

## License

This project is licensed under the [MIT License](LICENSE).

Third-party frontend assets in `app/web/static/vendor/` (Bootstrap, Marked, xterm.js, DOMPurify, Google Material Symbols, Pretendard) are governed by their respective licenses as listed in [NOTICE.txt](app/web/static/vendor/NOTICE.txt). Third-party components bundled in the Windows desktop installer are documented in [desktop/THIRD-PARTY-NOTICES.txt](desktop/THIRD-PARTY-NOTICES.txt). Windows 설치 파일에 포함된 Electron, NSIS와 플러그인의 고지는 [THIRD-PARTY-NOTICES.txt](desktop/THIRD-PARTY-NOTICES.txt)에 있으며 설치 폴더에도 함께 들어갑니다.
