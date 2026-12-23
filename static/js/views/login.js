import { api } from '../core/api.js';
import { $, html, on, render } from '../core/dom.js';
import { busy } from '../core/ui.js';

let done = null;
export function showLogin(next) {
  done = next;
  document.body.classList.remove('has-shell');
  render('#app', html`<main class="gate" id="main"><form data-submit="login" class="gate-form">
    <h1>PG Stock Analysis</h1><p>This copy is private. Enter its password to open it.</p>
    <input type="text" name="username" value="owner" autocomplete="username" hidden><label for="login-pw">Password</label>
    <input id="login-pw" name="password" type="password" autocomplete="current-password" required>
    <p class="field-error" id="login-error" role="alert"></p>
    <button class="btn btn-main" type="submit">Sign in</button>
    <p class="fine">The password is the APP_PASSWORD setting on the server.</p></form></main>`);
  $('#login-pw').focus();
}

on('submit', {
  login: (form) => busy($('button', form), 'Signing in', async () => {
    $('#login-error').textContent = '';
    try {
      await api.post('/api/login', { password: form.password.value });
      done?.();
    } catch (e) {
      $('#login-error').textContent = e.message;
      form.password.select();
    }
  }),
});

export async function logout() {
  navigator.serviceWorker?.controller?.postMessage('forget');
  try { await api.post('/api/logout'); } finally { location.reload(); }
}
