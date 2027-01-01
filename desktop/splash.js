'use strict';
const steps = [...document.querySelectorAll('[data-step]')], buttons = [...document.querySelectorAll('[data-act]')];
// Repeated updates must not make a screen reader repeat an unchanged status.
const write = (id, text) => { const node = document.getElementById(id); if (node.textContent !== text) node.textContent = text; };
for (const button of buttons) {
  button.hidden = true;
  button.onclick = () => codastSplash.act(button.dataset.act);
}
codastSplash.onState((state) => {
  const current = steps.findIndex((item) => item.dataset.step === state.step);
  steps.forEach((item, index) => { item.className = index < current ? 'done' : index === current ? 'now' : ''; });
  document.body.className = state.mode;
  const slow = state.mode === 'busy' && state.step === 'server' && state.seconds >= 60;
  write('title', state.title);
  write('detail', slow ? '평소보다 오래 걸리고 있습니다. 계속 기다리거나, 앱을 닫고 로그 파일을 확인하세요.' : state.detail);
  write('line', state.mode === 'confirm' ? '' : state.line);
  write('elapsed', state.mode === 'busy' ? `${state.seconds}초 지남, ` : '');
  write('log', state.log);
  for (const button of buttons) button.hidden = button.dataset.mode !== state.mode;
});
