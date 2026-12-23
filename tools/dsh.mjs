/** DSH 原生事件适配器。仅处理当前进程的新回合，不读取会话文件。 */
import { execFile } from 'node:child_process';
import { randomUUID } from 'node:crypto';

export const name = 'knowledge-brain-memory';

/** 过滤工具、思考和图片等非正文块。 */
function visible(message) {
  return (message?.content ?? [])
    .filter(block => block.type === 'text' && typeof block.text === 'string')
    .map(block => block.text).join('\n');
}

/** 通过标准输入投递到本机引擎。异常、超时和无效响应不干扰正常聊天。 */
function send(command, event) {
  const data = JSON.stringify(event);
  if (Buffer.byteLength(data) > 256 * 1024) return Promise.resolve('');
  return new Promise(resolve => {
    const child = execFile(command[0], command.slice(1),
      { timeout: 4000, windowsHide: true, maxBuffer: 16384 }, (error, stdout) => {
        if (error) return resolve('');
        try {
          const text = JSON.parse(stdout)?.hookSpecificOutput?.additionalContext;
          resolve(typeof text === 'string' && text.length <= 4096 ? text : '');
        } catch {
          resolve('');
        }
      });
    child.stdin.on('error', () => resolve(''));
    child.stdin.end(data);
  });
}

/** 用真实会话及回合号配对。注入内容使用独立来源，禁止下一轮当作人的输入再采集。 */
export function apply(ctx, config) {
  const command = config?.command;
  if (!Array.isArray(command) || !command.every(x => typeof x === 'string')
      || !command.length) return;
  const pending = new WeakMap();
  ctx.on('agent/pre-step', async ({ agent, turn }, next) => {
    const result = await next();
    const session = agent.session;
    const header = session.header;
    if (result.kind !== 'enter' || !header?.id || header.origin === 'subagent'
        || header.delegationDepth > 0) return result;
    const prompt = result.messages.filter(m => m.source?.kind === 'user')
      .map(visible).filter(Boolean).join('\n');
    if (!prompt) return result;
    // 会话头只记录启动目录。内置 working_directory 切换和恢复后，以宿主已提交的目录为准。
    let cwd;
    try {
      const directories = agent.ctx?.get?.('workingDirectory');
      cwd = directories ? directories.get(session) : header.cwd;
    } catch {
      return result;
    }
    if (!cwd) return result;
    const envelope = { cwd, session_id: header.id, turn_id: String(turn) };
    pending.set(session, { envelope, turn, answer: '' });
    const text = await send(command, { ...envelope, hook_event_name: 'UserPromptSubmit', prompt });
    if (!text || pending.get(session)?.envelope !== envelope) return result;
    const note = { id: randomUUID(), role: 'user', source: { kind: 'hooks-claude-code' },
      content: [{ type: 'text', text }] };
    return { ...result, messages: [...result.messages, note] };
  });

  // turn-stopping 时仍可能继续执行工具；只在最终提交完成后投递最后一条可见回答。
  ctx.on('session/event', (session, event) => {
    const current = pending.get(session);
    if (!current) return;
    // 切目录事件没有回合号。立即清掉旧目录的未配对输入，禁止把新项目的回答交给旧项目。
    if (event.type === 'working-directory/change') {
      pending.delete(session);
      void send(command, { ...current.envelope, hook_event_name: 'Stop', last_assistant_message: '' });
      return;
    }
    if (current.turn !== event.data?.turn) return;
    if (event.type === 'assistant/message' && !event.data.interrupted) {
      current.answer = visible(event.data.message);
    } else if (event.type === 'turn/end') {
      pending.delete(session);
      if (event.data.reason?.kind === 'completed' && current.answer) {
        void send(command, { ...current.envelope, hook_event_name: 'Stop',
          last_assistant_message: current.answer });
      }
    }
  });
}
