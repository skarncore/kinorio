import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { PairedDevice, PairingCodeOut, QuickConnectStart } from "../../types";

function formatMoment(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("ru-RU", {
    day: "numeric",
    month: "long",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function TvSection() {
  const [devices, setDevices] = useState<PairedDevice[]>([]);
  const [pairing, setPairing] = useState<PairingCodeOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmRevoke, setConfirmRevoke] = useState<string | null>(null);
  const [quickConnect, setQuickConnect] = useState<QuickConnectStart | null>(null);
  const [quickStatus, setQuickStatus] = useState<"idle" | "pending" | "ok">("idle");
  const [quickUser, setQuickUser] = useState<string | null>(null);
  const [quickBusy, setQuickBusy] = useState(false);
  const [quickError, setQuickError] = useState<string | null>(null);
  const [quickChecked, setQuickChecked] = useState(false);
  const [approveCode, setApproveCode] = useState("");
  const [approveBusy, setApproveBusy] = useState(false);
  const [approveMessage, setApproveMessage] = useState<string | null>(null);
  const [approveError, setApproveError] = useState<string | null>(null);
  const pollRef = useRef<number | null>(null);

  const stopPolling = () => {
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  useEffect(() => () => stopPolling(), []);

  const load = () => {
    api
      .pairedDevices()
      .then(setDevices)
      .catch((err) =>
        setError(err instanceof Error ? err.message : "Не удалось загрузить устройства"),
      );
  };

  useEffect(() => {
    load();
  }, []);

  useEffect(() => {
    api
      .jellyfinLinkStatus()
      .then((status) => {
        if (status.linked) {
          setQuickStatus("ok");
          setQuickUser(status.user_name);
        }
      })
      .catch(() => null)
      .finally(() => setQuickChecked(true));
  }, []);

  const startQuickConnect = async () => {
    setQuickBusy(true);
    setQuickError(null);
    setQuickUser(null);
    try {
      const started = await api.startJellyfinQuickConnect();
      setQuickConnect(started);
      setQuickStatus("pending");
      stopPolling();
      pollRef.current = window.setInterval(async () => {
        try {
          const result = await api.pollJellyfinQuickConnect(started.secret);
          if (result.status === "ok") {
            stopPolling();
            setQuickStatus("ok");
            setQuickUser(result.user_name);
          }
        } catch (err) {
          stopPolling();
          setQuickStatus("idle");
          setQuickError(
            err instanceof Error ? err.message : "Не удалось подтвердить Quick Connect",
          );
        }
      }, 2000);
    } catch (err) {
      setQuickError(
        err instanceof Error ? err.message : "Не удалось начать Quick Connect",
      );
    } finally {
      setQuickBusy(false);
    }
  };

  const approveQuickConnect = async () => {
    setApproveBusy(true);
    setApproveError(null);
    setApproveMessage(null);
    try {
      await api.approveJellyfinQuickConnect(approveCode);
      setApproveCode("");
      setApproveMessage(
        "Код подтверждён — Jellyfin на устройстве войдёт в аккаунт сам.",
      );
    } catch (err) {
      setApproveError(
        err instanceof Error ? err.message : "Не удалось подтвердить код",
      );
    } finally {
      setApproveBusy(false);
    }
  };

  const startPairing = async () => {
    setBusy(true);
    setError(null);
    try {
      setPairing(await api.startPairing());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось создать код");
    } finally {
      setBusy(false);
    }
  };

  const revoke = async (device: PairedDevice) => {
    setBusy(true);
    setError(null);
    try {
      await api.revokeDevice(device.id);
      setConfirmRevoke(null);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось отозвать устройство");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="title-section">
      <h2>Приложение для телевизора</h2>
      <div className="settings-row">
        <div className="settings-head">
          <strong>Android TV</strong>
          <span className="badge badge-quality">APK</span>
        </div>
        <p className="muted">
          Обёртка открывает CinePick на приставке без браузера: иконка в
          лаунчере, полный экран, управление пультом.
        </p>
        <ol className="muted tv-app-steps">
          <li>Скачайте APK на приставке (или на компьютере и передайте на неё).</li>
          <li>Разрешите установку из неизвестных источников и установите.</li>
          <li>
            При первом запуске укажите адрес сервера — например,{" "}
            <code>http://server.local:8000</code>.
          </li>
          <li>Адрес можно сменить клавишей <strong>MENU</strong> на пульте.</li>
        </ol>
        <div className="settings-actions">
          <a className="btn btn-primary" href="/api/app/android">
            Скачать APK
          </a>
        </div>
      </div>

      <div className="settings-row">
        <div className="settings-head">
          <strong>Подключение по коду</strong>
          <span className={`badge ${pairing ? "badge-ok" : "badge-lang"}`}>
            {pairing ? "код готов" : "не создан"}
          </span>
        </div>
        <p className="muted">
          Создайте одноразовый код и введите его на телевизоре вместе с адресом
          сервера. Пароль CinePick на TV не потребуется.
        </p>
        <div className="settings-actions">
          <button
            className="btn btn-primary"
            type="button"
            onClick={startPairing}
            disabled={busy}
          >
            {busy ? "Создаём…" : "Добавить телевизор"}
          </button>
        </div>
        {pairing && (
          <>
            <div className="pairing-code" aria-label="Код сопряжения">
              {pairing.code}
            </div>
            <p className="hint">
              Действует до {formatMoment(pairing.expires_at)}. Код одноразовый.
              На TV укажите адрес <code>{window.location.origin}</code> и этот
              код.
            </p>
            <p className="hint">
              На телевизоре откройте CinePick, укажите этот адрес и код. Пароль
              CinePick вводить не нужно.
            </p>
          </>
        )}
      </div>

      <div className="settings-row">
        <div className="settings-head">
          <strong>Jellyfin по коду</strong>
          <span
            className={`badge ${
              quickStatus === "ok" ? "badge-ok" : "badge-lang"
            }`}
          >
            {quickStatus === "ok"
              ? quickUser
                ? `привязан: ${quickUser}`
                : "привязан"
              : quickStatus === "pending"
                ? "ожидает подтверждения"
                : "не привязан"}
          </span>
        </div>
        <p className="muted">
          Привяжите аккаунт Jellyfin через Quick Connect, чтобы сервер CinePick
          работал с вашей историей и статусами без пароля Jellyfin.
        </p>
        {quickStatus === "pending" && quickConnect && (
          <>
            <div className="pairing-code">{quickConnect.code}</div>
            <p className="hint">
              Откройте Jellyfin на телефоне или ТВ, где вы уже вошли: профиль →
              Quick Connect → введите этот код. После подтверждения окно
              закроется само.
            </p>
          </>
        )}
        {quickError && <p className="form-error">{quickError}</p>}
        <div className="settings-actions">
          <button
            className="btn btn-ghost"
            type="button"
            onClick={startQuickConnect}
            disabled={quickBusy || quickStatus === "pending"}
          >
            {quickBusy
              ? "Создаём код…"
              : quickStatus === "ok"
                ? "Привязать заново"
                : "Привязать Jellyfin"}
          </button>
        </div>
      </div>

      <div className="settings-row">
        <div className="settings-head">
          <strong>Вход в Jellyfin на новом устройстве</strong>
        </div>
        <p className="muted">
          Jellyfin на телевизоре показывает код на экране входа Quick Connect.
          Введите его здесь — войдём в аккаунт без пароля Jellyfin.
        </p>
        {quickChecked && quickStatus !== "ok" ? (
          <p className="hint">
            Сначала привяжите Jellyfin к CinePick — блоком выше.
          </p>
        ) : (
          <div className="pairing-approve">
            <input
              className="input"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              placeholder="000000"
              aria-label="Код Jellyfin"
              value={approveCode}
              onChange={(event) => {
                setApproveCode(
                  event.target.value.replace(/\D/g, "").slice(0, 6),
                );
                setApproveError(null);
                setApproveMessage(null);
              }}
              disabled={approveBusy || !quickChecked}
            />
            <button
              className="btn btn-primary"
              type="button"
              onClick={() => void approveQuickConnect()}
              disabled={approveBusy || approveCode.length !== 6}
            >
              {approveBusy ? "Подтверждаем…" : "Подтвердить код"}
            </button>
          </div>
        )}
        {approveMessage && <p className="hint">{approveMessage}</p>}
        {approveError && <p className="form-error">{approveError}</p>}
      </div>

      <div className="settings-row">
        <div className="settings-head">
          <strong>Подключённые устройства</strong>
          <span className="badge badge-lang">{devices.length}</span>
        </div>
        {devices.length === 0 && (
          <p className="muted">Пока ни одно устройство не подключено по коду.</p>
        )}
        {devices.map((device) => (
          <div className="pairing-device" key={device.id}>
            <div className="settings-head">
              <strong>{device.name}</strong>
              <span
                className={`badge ${device.revoked ? "badge-danger" : "badge-ok"}`}
              >
                {device.revoked ? "отозвано" : "активно"}
              </span>
            </div>
            <p className="hint">
              {device.username} · создано {formatMoment(device.created_at)} ·
              последний вход {formatMoment(device.last_seen_at)}
            </p>
            {!device.revoked &&
              (confirmRevoke === device.id ? (
                <div className="settings-actions">
                  <span className="muted">Отозвать доступ этого TV?</span>
                  <button
                    className="btn btn-ghost"
                    type="button"
                    onClick={() => setConfirmRevoke(null)}
                    disabled={busy}
                  >
                    Отмена
                  </button>
                  <button
                    className="btn btn-primary"
                    type="button"
                    onClick={() => void revoke(device)}
                    disabled={busy}
                  >
                    Да, отозвать
                  </button>
                </div>
              ) : (
                <div className="settings-actions">
                  <button
                    className="btn btn-ghost"
                    type="button"
                    onClick={() => setConfirmRevoke(device.id)}
                  >
                    Отозвать
                  </button>
                </div>
              ))}
          </div>
        ))}
        {error && <p className="form-error">{error}</p>}
      </div>
    </section>
  );
}
