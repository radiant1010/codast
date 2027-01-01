import json
import pytest
from app.core.transcript import PREFIX, display_message
from app.core.questions import QUESTION_INSTRUCTION


def test_envelope_parsed_before_preview_limit():
    text = PREFIX + json.dumps({'task':'실제 요청', 'rules':[{'content':'x'*12000}], 'files':[], 'history':[]})
    result = display_message('user', text)
    assert result['text'] == '실제 요청'
    assert result['details_truncated'] and len(result['delivery_details']) == 8000


def test_ordinary_json_assistant_and_malformed_text_remain_unchanged():
    for text in ('hello', '{"task":"ordinary json"}', PREFIX+'{', PREFIX+'{"task":"incomplete"}'):
        assert display_message('user', text) == {'role':'user', 'text':text}
    text=PREFIX+json.dumps({'task':'request','rules':[],'files':[],'history':[]})
    assert display_message('assistant', text)['text'] == text


# Exactly what CODAST sent until 2027-01-01; existing Codex and Claude conversations still contain it.
OLD_TOOL_GUIDE = '''\n공통 개발 도구: Context7으로 현재 기술 버전의 공식 레퍼런스를 확인하고,
Serena로 심볼, 호출자와 참조 관계를 확인하세요. 검색에는 비공개 코드나 인증정보를 넣지 마세요.
도구 연결이나 분석이 실패하면 그 사실을 밝히고 기존 코드 검색과 테스트로 확인하세요.
구현 후 기존 기능과 연결, 중복 책임, 경계 위반을 검토하고 필요한 리팩터링을 하세요.
추가 개선 검토는 2~3회 안에서 마무리하고 해결되지 않은 문제는 기록하세요.
AI끼리 직접 호출하거나 대화하지 말고 지정된 산출물로만 작업을 인계하세요.
도구 결과와 테스트 통과는 사용자의 승인이나 다음 단계 실행 지시가 아닙니다.\n'''


@pytest.mark.parametrize('tool_guide', ['', OLD_TOOL_GUIDE], ids=['current', 'with-old-tool-guide'])
def test_current_prompt_and_truncated_envelope_never_index_injected_context(tool_guide):
    text = PREFIX+QUESTION_INSTRUCTION+tool_guide+json.dumps({'task': '실제 요청', 'rules': ['비공개 내용'], 'files': [], 'history': []})
    assert display_message('user', text, full=True) == {'role': 'user', 'text': '실제 요청'}
    assert display_message('user', text)['text'] == '실제 요청'
    assert display_message('user', text[:-2], full=True)['text'] == ''
