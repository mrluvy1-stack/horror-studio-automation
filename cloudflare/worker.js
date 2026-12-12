const YOUTUBE_SCOPE = "https://www.googleapis.com/auth/youtube.upload";
const UPLOAD_BUFFER_MS = 2 * 60 * 60 * 1000;

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status, headers: { "content-type": "application/json; charset=utf-8" },
  });
}
function html(message, status = 200) {
  return new Response(`<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"></head><body style="font-family:Arial,sans-serif;padding:32px"><h2>Horror Studio</h2><p>${message}</p></body></html>`, {
    status, headers: { "content-type": "text/html; charset=utf-8" },
  });
}
function isAuthorized(request, env) {
  const header = request.headers.get("authorization") || "";
  return !!env.WORKER_ACTION_SECRET && header === `Bearer ${env.WORKER_ACTION_SECRET}`;
}
async function telegramSend(env, chatId, text) {
  if (!env.TELEGRAM_BOT_TOKEN || !chatId) return;
  try {
    await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ chat_id: String(chatId), text: String(text).slice(0, 4000), disable_web_page_preview: true }),
    });
  } catch (_) {
    // Telegram notifications are best-effort and must not break scheduling.
  }
}
function localParts(date, timezone) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  }).formatToParts(date);
  const out = {};
  for (const p of parts) if (p.type !== "literal") out[p.type] = Number(p.value);
  return out;
}
function localDateString(date, timezone) {
  const p = localParts(date, timezone);
  return `${p.year}-${String(p.month).padStart(2,"0")}-${String(p.day).padStart(2,"0")}`;
}
function addDate(dateString, days) {
  const d = new Date(`${dateString}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}
function localToUtc(dateString, timeString, timezone) {
  const [year, month, day] = dateString.split("-").map(Number);
  const [hour, minute] = timeString.split(":").map(Number);
  const target = Date.UTC(year, month - 1, day, hour, minute, 0);
  let guess = target;
  for (let i = 0; i < 3; i++) {
    const p = localParts(new Date(guess), timezone);
    const represented = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second);
    guess = target - (represented - guess);
  }
  return new Date(guess);
}
function splitTimes(value, fallback) {
  return String(value || fallback).split(",").map(x => x.trim()).filter(Boolean);
}
async function ensureUpcomingJobs(env) {
  const timezone = env.APP_TIMEZONE || "Africa/Lagos";
  const days = 1; // Only create today's slots; tomorrow's slots are created tomorrow.
  const now = new Date();
  const today = localDateString(now, timezone);
  const longDay = Number(env.LONGFORM_WEEKDAY ?? 5); // Monday=0, Saturday=5
  const shortWeekday = splitTimes(env.SHORTS_PUBLISH_TIMES, "10:00,18:00").slice(0, 2);
  const shortSunday = splitTimes(env.SUNDAY_SHORTS_PUBLISH_TIMES, "09:00,14:00,19:00").slice(0, 3);
  for (let offset = 0; offset < days; offset++) {
    const date = addDate(today, offset);
    const jsDay = new Date(`${date}T12:00:00Z`).getUTCDay(); // Sunday=0
    const mondayFirstDay = (jsDay + 6) % 7;
    let slots;
    if (mondayFirstDay === longDay) {
      slots = [{ kind: "longform", time: env.LONGFORM_PUBLISH_TIME || "17:00" }];
    } else if (jsDay === 0) {
      slots = shortSunday.map(time => ({ kind: "short", time }));
    } else {
      slots = shortWeekday.map(time => ({ kind: "short", time }));
    }
    for (const slot of slots) {
      const publishAt = localToUtc(date, slot.time, timezone);
      if (publishAt.getTime() <= now.getTime()) continue;
      const key = `${date}:${slot.kind}:${slot.time}`;
      const id = crypto.randomUUID();
      const stamp = new Date().toISOString();
      await env.DB.prepare(`INSERT OR IGNORE INTO jobs
        (id,schedule_key,kind,publish_at,status,created_at,updated_at)
        VALUES(?,?,?,?,'queued',?,?)`)
        .bind(id, key, slot.kind, publishAt.toISOString(), stamp, stamp).run();
    }
  }
}
async function dispatchNextJob(env) {
  // Owner can pause all image/video generation until a specific instant (Lagos time).
  const pause = await env.DB.prepare("SELECT value FROM app_settings WHERE key='production_pause_until'").first();
  if (pause?.value && pause.value > new Date().toISOString()) return;
  // Production is deliberately single-file: never run two video jobs at once.
  const active = await env.DB.prepare("SELECT COUNT(*) AS n FROM jobs WHERE status IN ('processing','review_pending','approved')").first();
  if (Number(active?.n || 0) > 0) return;
  const now = new Date().toISOString();
  const cooldown = await env.DB.prepare("SELECT value FROM app_settings WHERE key='production_cooldown_until'").first();
  if (cooldown?.value && cooldown.value > now) return;
  const candidates = await env.DB.prepare(
    "SELECT * FROM jobs WHERE status='queued' AND (available_at IS NULL OR available_at<=?) ORDER BY publish_at"
  ).bind(now).all();
  const timezone = env.APP_TIMEZONE || "Africa/Lagos";
  const today = localDateString(new Date(), timezone);
  const job = (candidates.results || []).find(row => localDateString(new Date(row.publish_at), timezone) === today);
  if (!job) return;
  const stamp = new Date().toISOString();
  // Atomic guard closes the race between overlapping cron/webhook invocations.
  const claim = await env.DB.prepare(
    "UPDATE jobs SET status='processing',attempts=attempts+1,started_at=?,updated_at=?,error=NULL,progress_percent=0,progress_message='Starting production' WHERE id=? AND status='queued' AND NOT EXISTS (SELECT 1 FROM jobs WHERE status IN ('processing','review_pending','approved'))"
  ).bind(stamp, stamp, job.id).run();
  if (Number(claim?.meta?.changes || 0) !== 1) return;
  const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/actions/workflows/production.yml/dispatches`;
  try {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        "authorization": `Bearer ${env.GITHUB_TOKEN}`,
        "accept": "application/vnd.github+json",
        "x-github-api-version": "2022-11-28",
        "content-type": "application/json",
        "user-agent": "horror-studio-control-plane",
      },
      body: JSON.stringify({
        ref: env.GITHUB_REF || "main",
        inputs: { job_id: job.id, kind: job.kind, publish_at: job.publish_at },
      }),
    });
    if (!response.ok) {
      const detail = (await response.text()).slice(0, 800);
      const status = Number(job.attempts || 0) + 1 >= 3 ? "failed" : "queued";
      await env.DB.prepare(
        "UPDATE jobs SET status=?,error=?,started_at=NULL,updated_at=? WHERE id=?"
      ).bind(status, `GitHub dispatch failed (${response.status}): ${detail}`, new Date().toISOString(), job.id).run();
      if (status === "failed") await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
        `Horror Studio could not start production after three attempts. Job ${job.id.slice(0,8)}.`);
    }
  } catch (error) {
    const status = Number(job.attempts || 0) >= 3 ? "failed" : "queued";
    await env.DB.prepare(
      "UPDATE jobs SET status=?,error=?,started_at=NULL,updated_at=? WHERE id=?"
    ).bind(status, "GitHub dispatch network error", new Date().toISOString(), job.id).run();
    if (status === "failed") await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
      `Horror Studio could not dispatch job ${job.id.slice(0,8)} after three attempts.`);
  }
}
async function expireStuckJobs(env) {
  const cutoff = new Date(Date.now() - 5 * 60 * 60 * 1000).toISOString();
  const stuck = await env.DB.prepare(
    "SELECT id FROM jobs WHERE status IN ('processing','review_pending','approved') AND updated_at<?"
  ).bind(cutoff).all();
  for (const row of stuck.results || []) {
    await env.DB.prepare(
      "UPDATE jobs SET status='failed',error=?,updated_at=? WHERE id=? AND status='processing'"
    ).bind("GitHub production run did not report back within two hours. Check Actions before retrying.", new Date().toISOString(), row.id).run();
    await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
      `Horror Studio production timed out for job ${row.id.slice(0,8)}. Check GitHub Actions before retrying.`);
  }
}
async function expireMissedJobs(env) {
  const timezone = env.APP_TIMEZONE || "Africa/Lagos";
  const today = localDateString(new Date(), timezone);
  const queued = await env.DB.prepare("SELECT id,publish_at FROM jobs WHERE status='queued' ORDER BY publish_at").all();
  for (const job of queued.results || []) {
    const scheduledDate = localDateString(new Date(job.publish_at), timezone);
    if (scheduledDate < today) {
      const stamp = new Date().toISOString();
      const result = await env.DB.prepare("UPDATE jobs SET status='expired',error=?,progress_message='Missed scheduled day; not carried forward',updated_at=? WHERE id=? AND status='queued'")
        .bind("Scheduled slot " + scheduledDate + " was missed. It expired and will not publish on a later day.", stamp, job.id).run();
      if (Number(result?.meta?.changes || 0) > 0) await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
        "Horror Studio expired job " + job.id.slice(0,8) + " because its scheduled day (" + scheduledDate + ") has passed. It will not be published tomorrow.");
    }
  }
}
async function runScheduler(env) {
  await ensureUpcomingJobs(env);
  await expireMissedJobs(env);
  await expireStuckJobs(env);
  await dispatchNextJob(env);
}
async function scheduleSummary(env) {
  const timezone = env.APP_TIMEZONE || "Africa/Lagos";
  const longDay = Number(env.LONGFORM_WEEKDAY ?? 5);
  const weekdays = splitTimes(env.SHORTS_PUBLISH_TIMES, "10:00,18:00").slice(0, 2);
  const sunday = splitTimes(env.SUNDAY_SHORTS_PUBLISH_TIMES, "09:00,14:00,19:00").slice(0, 3);
  const longTime = env.LONGFORM_PUBLISH_TIME || "17:00";
  const names = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"];
  const lines = names.map((name, i) => i === longDay
    ? `${name}: long-form at ${longTime} (no Shorts)`
    : i === 6 ? `${name}: ${sunday.length} Shorts at ${sunday.join(", ")}`
    : `${name}: ${weekdays.length} Shorts at ${weekdays.join(", ")}`);
  return `Timezone: ${timezone}\n${lines.join("\n")}`;
}
async function ensureAppSettings(env) {
  await env.DB.prepare("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)").run();
}
async function getAutoPublish(env) {
  await ensureAppSettings(env);
  const row = await env.DB.prepare("SELECT value FROM app_settings WHERE key='auto_publish'").first();
  return row?.value === "true";
}
async function handleTelegram(request, env) {
  if (request.headers.get("x-telegram-bot-api-secret-token") !== env.TELEGRAM_WEBHOOK_SECRET) {
    return new Response("unauthorized", { status: 401 });
  }
  const update = await request.json();
  await ensureAppSettings(env);
  if (update.callback_query) {
    const query = update.callback_query;
    if (String(query.from?.id) !== String(env.TELEGRAM_ALLOWED_USER_ID)) return json({ ok: true });
    const match = String(query.data || "").match(/^(approve|reject):([a-zA-Z0-9-]{1,64})$/);
    if (match) {
      const [, decision, jobId] = match;
      const nextStatus = decision === "approve" ? "approved" : "rejected";
      const result = await env.DB.prepare(
        "UPDATE jobs SET status=?,progress_message=?,updated_at=? WHERE id=? AND status='review_pending'"
      ).bind(nextStatus, decision === "approve" ? "Approved by channel owner" : "Rejected by channel owner",
        new Date().toISOString(), jobId).run();
      const changed = Number(result?.meta?.changes || 0) > 0;
      await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/answerCallbackQuery`, {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ callback_query_id: query.id, text: changed ? (decision === "approve" ? "Approved. Preparing YouTube upload." : "Rejected. It will not be uploaded.") : "This review is no longer waiting for a decision." }),
      });
      if (changed) await telegramSend(env, query.message?.chat?.id || env.TELEGRAM_ALLOWED_USER_ID,
        decision === "approve" ? `Approved: job ${jobId.slice(0,8)}. Horror Studio will now upload and schedule it.` : `Rejected: job ${jobId.slice(0,8)}. Nothing will be uploaded.`);
    }
    return json({ ok: true });
  }
  const message = update.message || update.edited_message;
  if (!message?.text || !message.from) return json({ ok: true });
  if (String(message.from.id) !== String(env.TELEGRAM_ALLOWED_USER_ID)) return json({ ok: true });
  const chatId = message.chat.id;
  const command = message.text.trim().split(/\s+/)[0].split("@")[0].toLowerCase();
  if (["/start","/help"].includes(command)) {
    await telegramSend(env, chatId,
      "Horror Studio controls\n/status — production status\n/schedule — weekly publishing plan\n/queue — production queue\n/publish — YouTube releases\n/usage — daily image budget\n/auth — connect YouTube");
  } else if (command === "/status") {
    const counts = await env.DB.prepare("SELECT status,COUNT(*) AS n FROM jobs GROUP BY status").all();
    const usage = await currentUsage(env);
    const credentials = await env.DB.prepare("SELECT key FROM credentials WHERE key='youtube'").first();
    const lines = (counts.results || []).map(x => `${x.status}: ${x.n}`);
    const autoPublish = await getAutoPublish(env);
    await telegramSend(env, chatId,
      `Horror Studio control plane online.\n${lines.join("\n") || "No jobs yet."}\nImage usage: ${usage.images}/${usage.limit} UTC today.\nYouTube: ${credentials ? "connected" : "not connected"}.\nAuto-publish: ${autoPublish ? "ON" : "OFF"}.`);
  } else if (command === "/schedule") {
    await telegramSend(env, chatId, await scheduleSummary(env));
  } else if (command === "/queue") {
    const rows = await env.DB.prepare(
      "SELECT id,kind,status,publish_at,error,story_json,progress_percent,progress_message FROM jobs WHERE status NOT IN ('scheduled') ORDER BY created_at DESC LIMIT 10"
    ).all();
    const lines = (rows.results || []).map(x =>
      `${x.kind} | ${x.status} | ${x.progress_percent || 0}% | ${x.id.slice(0,8)} | ${x.story_json ? (JSON.parse(x.story_json).title || "") : ""} | ${x.publish_at}${x.progress_message ? "\n" + x.progress_message : ""}${x.error ? "\n" + x.error.slice(0,140) : ""}`);
    await telegramSend(env, chatId, lines.join("\n\n") || "Production queue is empty.");
  } else if (command === "/publish") {
    const rows = await env.DB.prepare(
      "SELECT kind,status,publish_at,youtube_video_id,error,story_json FROM jobs WHERE status='scheduled' ORDER BY publish_at DESC LIMIT 10"
    ).all();
    const lines = (rows.results || []).map(x =>
      `${x.kind} | ${x.publish_at} | ${x.story_json ? (JSON.parse(x.story_json).title || "") : ""} | ${x.youtube_video_id ? "https://youtu.be/" + x.youtube_video_id : ""}${x.error ? "\nNote: " + x.error.slice(0,120) : ""}`);
    await telegramSend(env, chatId, lines.join("\n\n") || "No YouTube videos have been scheduled yet.");
  } else if (command === "/usage") {
    const usage = await currentUsage(env);
    await telegramSend(env, chatId,
      `Cloudflare image usage today (UTC): ${usage.images}/${usage.limit}.\nRemaining internal budget: ${Math.max(0,usage.limit-usage.images)}.\nGeneration pauses at the cap; no paid upgrade is automatic.`);
  } else if (command === "/autopublish") {
    const choice = (message.text.trim().split(/\s+/)[1] || "").toLowerCase();
    if (!["on","off"].includes(choice)) {
      await telegramSend(env, chatId, `Auto-publish is currently ${await getAutoPublish(env) ? "ON" : "OFF"}.\nUse /autopublish on or /autopublish off.`);
    } else {
      await env.DB.prepare("INSERT INTO app_settings(key,value,updated_at) VALUES('auto_publish',?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at")
        .bind(choice === "on" ? "true" : "false", new Date().toISOString()).run();
      await telegramSend(env, chatId, choice === "on"
        ? "Auto-publish is ON. New finished videos will be uploaded and scheduled without waiting for a Telegram approval. Turn it off anytime with /autopublish off."
        : "Auto-publish is OFF. Every finished video will be sent to Telegram and wait for your approval.");
    }
  } else if (command === "/auth") {
    if (!env.GOOGLE_CLIENT_ID || !env.GOOGLE_CLIENT_SECRET || !env.YOUTUBE_OAUTH_REDIRECT_URI || !env.TOKEN_ENCRYPTION_KEY) {
      await telegramSend(env, chatId, "YouTube OAuth is not configured on the Cloudflare Worker yet.");
    } else {
      const state = crypto.randomUUID();
      await env.DB.prepare("INSERT INTO oauth_states(state,created_at) VALUES(?,?)")
        .bind(state, Date.now()).run();
      const params = new URLSearchParams({
        client_id: env.GOOGLE_CLIENT_ID,
        redirect_uri: env.YOUTUBE_OAUTH_REDIRECT_URI,
        response_type: "code",
        scope: YOUTUBE_SCOPE,
        access_type: "offline",
        prompt: "consent",
        state,
      });
      await telegramSend(env, chatId,
        `Open this Google link and approve YouTube upload access (expires in 15 minutes):\nhttps://accounts.google.com/o/oauth2/v2/auth?${params.toString()}`);
    }
  } else {
    await telegramSend(env, chatId, "Unknown command. Send /help.");
  }
  return json({ ok: true });
}
function toBase64(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}
function fromBase64(value) {
  return Uint8Array.from(atob(value), c => c.charCodeAt(0));
}
async function encryptionKey(secret) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(secret));
  return crypto.subtle.importKey("raw", digest, { name: "AES-GCM" }, false, ["encrypt","decrypt"]);
}
async function encryptSecret(secret, plaintext) {
  const key = await encryptionKey(secret);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const encrypted = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, new TextEncoder().encode(plaintext));
  return { iv_b64: toBase64(iv), ciphertext_b64: toBase64(new Uint8Array(encrypted)) };
}
async function decryptSecret(secret, ivB64, cipherB64) {
  const key = await encryptionKey(secret);
  const decrypted = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv: fromBase64(ivB64) }, key, fromBase64(cipherB64)
  );
  return new TextDecoder().decode(decrypted);
}
async function oauthCallback(request, env) {
  const url = new URL(request.url);
  const state = url.searchParams.get("state");
  const code = url.searchParams.get("code");
  const error = url.searchParams.get("error");
  if (error) return html("Google authorization was declined. Return to Telegram and send /auth again.", 400);
  if (!state || !code) return html("OAuth code or state is missing.", 400);
  const saved = await env.DB.prepare("SELECT created_at FROM oauth_states WHERE state=?").bind(state).first();
  if (!saved || Date.now() - Number(saved.created_at) > 900000) {
    return html("This authorization link expired. Return to Telegram and send /auth again.", 400);
  }
  await env.DB.prepare("DELETE FROM oauth_states WHERE state=?").bind(state).run();
  const form = new URLSearchParams({
    code, client_id: env.GOOGLE_CLIENT_ID, client_secret: env.GOOGLE_CLIENT_SECRET,
    redirect_uri: env.YOUTUBE_OAUTH_REDIRECT_URI, grant_type: "authorization_code",
  });
  const tokenResponse = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" }, body: form,
  });
  const token = await tokenResponse.json();
  if (!tokenResponse.ok || !token.refresh_token) {
    return html("Google did not return a refresh token. Revoke the previous consent and try /auth again.", 400);
  }
  token.expires_at = Date.now() + Number(token.expires_in || 3600) * 1000;
  const encrypted = await encryptSecret(env.TOKEN_ENCRYPTION_KEY, JSON.stringify(token));
  await env.DB.prepare(`INSERT INTO credentials(key,iv_b64,ciphertext_b64,updated_at)
    VALUES('youtube',?,?,?) ON CONFLICT(key) DO UPDATE SET
    iv_b64=excluded.iv_b64,ciphertext_b64=excluded.ciphertext_b64,updated_at=excluded.updated_at`)
    .bind(encrypted.iv_b64, encrypted.ciphertext_b64, new Date().toISOString()).run();
  await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID, "Horror Studio is now connected to YouTube.");
  return html("YouTube authorization saved securely. Return to Telegram; Horror Studio is connected.");
}
async function currentUsage(env) {
  const day = new Date().toISOString().slice(0,10);
  const row = await env.DB.prepare("SELECT images FROM image_usage WHERE utc_day=?").bind(day).first();
  return { utc_day: day, images: Number(row?.images || 0), limit: Number(env.DAILY_IMAGE_LIMIT || 80) };
}
async function reserveUsage(request, env) {
  if (!isAuthorized(request, env)) return json({ error: "unauthorized" }, 401);
  const body = await request.json();
  const configuredLimit = Math.max(1, Math.min(200, Number(env.DAILY_IMAGE_LIMIT || 80)));
  const requestedLimit = Math.max(1, Math.min(200, Number(body.limit || configuredLimit)));
  const limit = Math.min(configuredLimit, requestedLimit);
  const day = new Date().toISOString().slice(0,10);
  const stamp = new Date().toISOString();
  const row = await env.DB.prepare(`INSERT INTO image_usage(utc_day,images,updated_at)
    VALUES(?,1,?) ON CONFLICT(utc_day) DO UPDATE SET
    images=images+1,updated_at=excluded.updated_at
    WHERE image_usage.images < ? RETURNING images`)
    .bind(day, stamp, limit).first();
  if (!row) return json({ error: "daily_image_budget_exhausted", utc_day: day, limit }, 429);
  return json({ utc_day: day, used: Number(row.images), limit, remaining: limit - Number(row.images) });
}
async function youtubeToken(request, env) {
  if (!isAuthorized(request, env)) return json({ error: "unauthorized" }, 401);
  const row = await env.DB.prepare("SELECT iv_b64,ciphertext_b64 FROM credentials WHERE key='youtube'").first();
  if (!row) return json({ error: "youtube_not_connected" }, 404);
  let token = JSON.parse(await decryptSecret(env.TOKEN_ENCRYPTION_KEY, row.iv_b64, row.ciphertext_b64));
  if (Number(token.expires_at || 0) < Date.now() + 60000) {
    const form = new URLSearchParams({
      client_id: env.GOOGLE_CLIENT_ID, client_secret: env.GOOGLE_CLIENT_SECRET,
      refresh_token: token.refresh_token, grant_type: "refresh_token",
    });
    const response = await fetch("https://oauth2.googleapis.com/token", {
      method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" }, body: form,
    });
    const refreshed = await response.json();
    if (!response.ok) return json({ error: "youtube_token_refresh_failed" }, 502);
    token.access_token = refreshed.access_token;
    token.expires_at = Date.now() + Number(refreshed.expires_in || 3600) * 1000;
    if (refreshed.refresh_token) token.refresh_token = refreshed.refresh_token;
    const encrypted = await encryptSecret(env.TOKEN_ENCRYPTION_KEY, JSON.stringify(token));
    await env.DB.prepare("UPDATE credentials SET iv_b64=?,ciphertext_b64=?,updated_at=? WHERE key='youtube'")
      .bind(encrypted.iv_b64, encrypted.ciphertext_b64, new Date().toISOString()).run();
  }
  return json({
    token: token.access_token,
    refresh_token: token.refresh_token,
    token_uri: "https://oauth2.googleapis.com/token",
    client_id: env.GOOGLE_CLIENT_ID,
    client_secret: env.GOOGLE_CLIENT_SECRET,
    scopes: [YOUTUBE_SCOPE],
    expiry: new Date(token.expires_at).toISOString(),
  });
}
async function cooldownNextJob(env, completedJobId) {
  await ensureAppSettings(env);
  const next = await env.DB.prepare(
    "SELECT id,publish_at FROM jobs WHERE status='queued' AND id<>? ORDER BY publish_at LIMIT 1"
  ).bind(completedJobId).first();
  const nowMs = Date.now();
  const hoursUntilRelease = next ? (new Date(next.publish_at).getTime() - nowMs) / 3600000 : 0;
  const waitHours = hoursUntilRelease >= 12 ? 5 : hoursUntilRelease >= 6 ? 2 : 1;
  const availableAt = new Date(nowMs + waitHours * 3600000).toISOString();
  await env.DB.prepare(
    "INSERT INTO app_settings(key,value,updated_at) VALUES('production_cooldown_until',?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at"
  ).bind(availableAt, new Date().toISOString()).run();
  if (next) {
    await env.DB.prepare(
      "UPDATE jobs SET available_at=CASE WHEN available_at IS NULL OR available_at<? THEN ? ELSE available_at END,updated_at=? WHERE id=? AND status='queued'"
    ).bind(availableAt, availableAt, new Date().toISOString(), next.id).run();
  }
  await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
    `Horror Studio finished the previous job. The next video will start after a ${waitHours}-hour cooldown.`);
}
async function markJobUploaded(request, env, jobId) {
  if (!isAuthorized(request, env)) return json({ error: "unauthorized" }, 401);
  const body = await request.json();
  if (!body.youtube_video_id) return json({ error: "youtube_video_id_required" }, 400);
  const stamp = new Date().toISOString();
  await env.DB.prepare("UPDATE jobs SET status='scheduled',youtube_video_id=?,story_json=?,started_at=NULL,error=NULL,progress_percent=100,progress_message='Scheduled on YouTube',updated_at=? WHERE id=?")
    .bind(body.youtube_video_id, body.story ? JSON.stringify(body.story) : null, stamp, jobId).run();
  await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
    `Horror Studio video accepted by YouTube: https://youtu.be/${body.youtube_video_id}\nRelease: ${body.publish_at || "scheduled"}`);
  await cooldownNextJob(env, jobId);
  await dispatchNextJob(env);
  return json({ ok: true });
}
async function sendReviewVideo(request, env, jobId) {
  if (!isAuthorized(request, env)) return json({ error: "unauthorized" }, 401);
  const form = await request.formData();
  const video = form.get("video");
  const caption = String(form.get("caption") || "Horror Studio video ready for your review.").slice(0,1000);
  const storyRaw = String(form.get("story_json") || "{}");
  if (!video || typeof video.stream !== "function") return json({ error: "video_file_required" }, 400);
  if (video.size > 49 * 1024 * 1024) return json({ error: "telegram_video_limit", message: "Telegram bot upload limit is 50 MB. Reduce the rendered MP4 size and retry." }, 413);
  const row = await env.DB.prepare("SELECT status FROM jobs WHERE id=?").bind(jobId).first();
  if (!row || row.status !== "processing") return json({ error: "job_not_processing" }, 409);
  let story = {};
  try { story = JSON.parse(storyRaw); } catch (_) { return json({ error: "invalid_story_json" }, 400); }
  await env.DB.prepare("UPDATE jobs SET status='review_pending',story_json=?,progress_percent=100,progress_message='Sending video to Telegram for approval',updated_at=? WHERE id=? AND status='processing'")
    .bind(JSON.stringify(story), new Date().toISOString(), jobId).run();
  const outgoing = new FormData();
  outgoing.append("chat_id", String(env.TELEGRAM_ALLOWED_USER_ID));
  outgoing.append("video", video, video.name || "horror-studio-review.mp4");
  outgoing.append("supports_streaming", "true");
  outgoing.append("caption", caption);
  outgoing.append("reply_markup", JSON.stringify({ inline_keyboard: [[
    { text: "Approve & schedule", callback_data: `approve:${jobId}` },
    { text: "Reject", callback_data: `reject:${jobId}` },
  ]] }));
  const response = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendVideo`, { method: "POST", body: outgoing });
  const result = await response.json();
  if (!response.ok || !result.ok) {
    await env.DB.prepare("UPDATE jobs SET status='processing',progress_message='Telegram delivery failed',updated_at=? WHERE id=? AND status='review_pending'")
      .bind(new Date().toISOString(), jobId).run();
    return json({ error: "telegram_delivery_failed", detail: String(result.description || response.statusText).slice(0,300) }, 502);
  }
  await env.DB.prepare("UPDATE jobs SET progress_message='Video sent to Telegram for approval',updated_at=? WHERE id=? AND status='review_pending'")
    .bind(new Date().toISOString(), jobId).run();
  // One-off manual review can temporarily pause auto-publishing for this job,
  // then restore the owner's normal auto-publish preference once the review
  // message has actually been delivered. The current runner still waits for
  // this job's explicit approval.
  const restoreFlag = await env.DB.prepare("SELECT value FROM app_settings WHERE key='restore_auto_publish_after_review'").first();
  if (restoreFlag?.value === "true") {
    const stamp = new Date().toISOString();
    await env.DB.prepare("INSERT INTO app_settings(key,value,updated_at) VALUES('auto_publish','true',?) ON CONFLICT(key) DO UPDATE SET value='true',updated_at=excluded.updated_at").bind(stamp).run();
    await env.DB.prepare("UPDATE app_settings SET value='false',updated_at=? WHERE key='restore_auto_publish_after_review'").bind(stamp).run();
    await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID, "Manual review delivered. Automatic publishing has been restored for future jobs; this video still needs your approval.");
  }
  return json({ ok: true, telegram_message_id: result.result?.message_id });
}
async function progressJob(request, env, jobId) {
  if (!isAuthorized(request, env)) return json({ error: "unauthorized" }, 401);
  const body = await request.json();
  const percent = Math.max(0, Math.min(99, Number(body.percent || 0)));
  const message = String(body.message || "Working").slice(0,180);
  const previous = await env.DB.prepare("SELECT progress_percent FROM jobs WHERE id=? AND status='processing'").bind(jobId).first();
  await env.DB.prepare(
    "UPDATE jobs SET progress_percent=?,progress_message=?,updated_at=? WHERE id=? AND status='processing'"
  ).bind(percent, message, new Date().toISOString(), jobId).run();
  if (previous && Math.floor(Number(percent)/10) > Math.floor(Number(previous.progress_percent || 0)/10)) {
    await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
      `Horror Studio production: ${percent}%\\n${message}`);
  }
  return json({ ok: true });
}
async function getJob(request, env, jobId) {
  if (!isAuthorized(request, env)) return json({ error: "unauthorized" }, 401);
  const row = await env.DB.prepare(
    "SELECT id,kind,publish_at,status,story_json FROM jobs WHERE id=?"
  ).bind(jobId).first();
  if (!row) return json({ error: "job_not_found" }, 404);
  return json(row);
}
async function completeJob(request, env, jobId) {
  if (!isAuthorized(request, env)) return json({ error: "unauthorized" }, 401);
  const body = await request.json();
  const stamp = new Date().toISOString();
  if (body.status === "deferred" && body.retry_at) {
    const job = await env.DB.prepare("SELECT publish_at FROM jobs WHERE id=?").bind(jobId).first();
    const retryAt = new Date(body.retry_at);
    const publishAt = new Date(job?.publish_at || 0);
    if (Number.isFinite(retryAt.getTime())) {
      await env.DB.prepare("UPDATE jobs SET status='queued',available_at=?,error=?,story_json=?,started_at=NULL,progress_percent=0,progress_message='Paused until UTC reset',updated_at=? WHERE id=?")
        .bind(retryAt.toISOString(), String(body.error || "Daily image budget exhausted").slice(0,2000),
          body.story ? JSON.stringify(body.story) : null, stamp, jobId).run();
      await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
        `Horror Studio paused job ${String(jobId).slice(0,8)} until ${retryAt.toISOString()} UTC. It will resume automatically.`);
    } else {
      await env.DB.prepare("UPDATE jobs SET status='failed',error=?,story_json=?,started_at=NULL,progress_message='Failed',updated_at=? WHERE id=?")
        .bind("Daily image budget was exhausted too close to the scheduled release; this slot was skipped.",
          body.story ? JSON.stringify(body.story) : null, stamp, jobId).run();
      await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
        `Horror Studio skipped job ${String(jobId).slice(0,8)} because the image budget reset would be too late for its release.`);
    }
  } else if (body.status === "rejected") {
    await env.DB.prepare("UPDATE jobs SET status='rejected',error='Rejected during Telegram review; not uploaded.',started_at=NULL,updated_at=? WHERE id=?")
      .bind(stamp, jobId).run();
    await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID, `Job ${String(jobId).slice(0,8)} was rejected and will not be uploaded.`);
  } else if (body.status === "scheduled" && body.youtube_video_id) {
    const existing = await env.DB.prepare("SELECT status FROM jobs WHERE id=?").bind(jobId).first();
    await env.DB.prepare("UPDATE jobs SET status='scheduled',youtube_video_id=?,error=?,story_json=?,started_at=NULL,progress_percent=100,progress_message='Scheduled on YouTube',updated_at=? WHERE id=?")
      .bind(body.youtube_video_id, body.warning || null, body.story ? JSON.stringify(body.story) : null, stamp, jobId).run();
    if (existing?.status !== "scheduled") {
      await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
        `Horror Studio video scheduled: https://youtu.be/${body.youtube_video_id}\nRelease: ${body.publish_at || "as scheduled"}${body.warning ? "\nNote: " + body.warning.slice(0,700) : ""}`);
    }
  } else {
    await env.DB.prepare("UPDATE jobs SET status='failed',youtube_video_id=COALESCE(?,youtube_video_id),error=?,story_json=?,started_at=NULL,progress_message='Failed',updated_at=? WHERE id=?")
      .bind(body.youtube_video_id || null, String(body.error || "Production failed").slice(0,2000), body.story ? JSON.stringify(body.story) : null, stamp, jobId).run();
    await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
      `Horror Studio production failed for job ${String(jobId).slice(0,8)}.\n${String(body.error || "Unknown error").slice(0,1000)}`);
  }
  await cooldownNextJob(env, jobId);
  await dispatchNextJob(env);
  return json({ ok: true });
}
async function ensureReviewWebhook(env) {
  await ensureAppSettings(env);
  const row = await env.DB.prepare("SELECT value FROM app_settings WHERE key='telegram_webhook_version'").first();
  if (row?.value === "callback-updates-v1") return true;
  const request = new Request("https://horror-studio.luvy.workers.dev/internal/telegram/set-webhook", {
    method: "POST",
    headers: { authorization: `Bearer ${env.WORKER_ACTION_SECRET}` },
  });
  try {
    const response = await setTelegramWebhook(request, env);
    let result = {};
    try { result = await response.json(); } catch (_) {}
    if (!response.ok || !result.ok) return false;
    await env.DB.prepare("INSERT INTO app_settings(key,value,updated_at) VALUES('telegram_webhook_version','callback-updates-v1',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at")
      .bind(new Date().toISOString()).run();
    return true;
  } catch (_) {
    return false;
  }
}
async function setTelegramWebhook(request, env) {
  if (!isAuthorized(request, env)) return json({ error: "unauthorized" }, 401);
  const origin = new URL(request.url).origin;
  const response = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/setWebhook`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({
      url: `${origin}/telegram/webhook`,
      secret_token: env.TELEGRAM_WEBHOOK_SECRET,
      allowed_updates: ["message","callback_query"],
    }),
  });
  return new Response(await response.text(), { status: response.status, headers: { "content-type": "application/json" } });
}
export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname === "/health" && request.method === "GET") return json({ ok: true, service: "horror-studio-control-plane" });
    if (url.pathname === "/telegram/webhook" && request.method === "POST") return handleTelegram(request, env);
    if (url.pathname === "/oauth/youtube/callback" && request.method === "GET") return oauthCallback(request, env);
    if (url.pathname === "/internal/usage/reserve" && request.method === "POST") return reserveUsage(request, env);
    if (url.pathname === "/internal/dispatch" && request.method === "POST") {
      if (!isAuthorized(request, env)) return json({ error: "unauthorized" }, 401);
      await ensureUpcomingJobs(env);
      await expireMissedJobs(env);
      await expireStuckJobs(env);
      await dispatchNextJob(env);
      const active = await env.DB.prepare("SELECT id,kind,status,progress_message FROM jobs WHERE status IN ('processing','review_pending','approved') ORDER BY updated_at DESC LIMIT 1").first();
      return json({ ok: true, active: active || null });
    }
    if (url.pathname === "/internal/usage" && request.method === "GET") {
      if (!isAuthorized(request, env)) return json({ error: "unauthorized" }, 401);
      return json(await currentUsage(env));
    }
    if (url.pathname === "/internal/settings" && request.method === "GET") {
      if (!isAuthorized(request, env)) return json({ error: "unauthorized" }, 401);
      return json({ auto_publish: await getAutoPublish(env) });
    }
    if (url.pathname === "/internal/youtube-token" && request.method === "GET") return youtubeToken(request, env);
    if (url.pathname === "/internal/telegram/set-webhook" && request.method === "POST") return setTelegramWebhook(request, env);
    const reviewMatch = url.pathname.match(/^\/internal\/jobs\/([a-zA-Z0-9-]+)\/review-video$/);
    if (reviewMatch && request.method === "POST") return sendReviewVideo(request, env, reviewMatch[1]);
    const match = url.pathname.match(/^\/internal\/jobs\/([a-zA-Z0-9-]+)\/complete$/);
    if (match && request.method === "POST") return completeJob(request, env, match[1]);
    const uploadedMatch = url.pathname.match(/^\/internal\/jobs\/([a-zA-Z0-9-]+)\/uploaded$/);
    if (uploadedMatch && request.method === "POST") return markJobUploaded(request, env, uploadedMatch[1]);
    const progressMatch = url.pathname.match(/^\/internal\/jobs\/([a-zA-Z0-9-]+)\/progress$/);
    if (progressMatch && request.method === "POST") return progressJob(request, env, progressMatch[1]);
    const jobMatch = url.pathname.match(/^\/internal\/jobs\/([a-zA-Z0-9-]+)$/);
    if (jobMatch && request.method === "GET") return getJob(request, env, jobMatch[1]);
    return json({ error: "not_found" }, 404);
  },
  async scheduled(event, env, ctx) {
    ctx.waitUntil((async () => {
      const webhookReady = await ensureReviewWebhook(env);
      if (!webhookReady) {
        await telegramSend(env, env.TELEGRAM_ALLOWED_USER_ID,
          "Horror Studio paused scheduling because Telegram review buttons could not be registered. No video will be uploaded without the review controls.");
        return;
      }
      await runScheduler(env);
    })());
  },
};
