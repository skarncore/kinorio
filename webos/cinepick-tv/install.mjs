#!/usr/bin/env node
/**
 * Автоустановщик CinePick на LG webOS TV через Developer Mode.
 *
 * Запускает официальный @webos-tools/cli через npx:
 *   1. добавляет телевизор (IP, SSH prisoner@9922);
 *   2. забирает SSH-ключ с телевизора по passphrase из Developer Mode;
 *   3. ставит cinepick-tv.ipk и запускает приложение.
 *
 * Требуется Node.js 20+ (при отсутствии автоустановщик bootstrap/install
 * скачивает официальную сборку сам) и компьютер в той же сети, что и телевизор.
 */
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import readline from "node:readline";
import { fileURLToPath } from "node:url";

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const IPK = path.join(ROOT, "cinepick-tv.ipk");
const APP_ID = "com.cinepick.webos";
const CLI_PACKAGE = "@webos-tools/cli";
let dryRun = false;

// npx ставится вместе с Node.js. Если Node.js из официальной сборки
// (в том числе скачанный bootstrap), запускаем его npx-cli.js напрямую,
// не полагаясь на PATH. Иначе — системный npx.
function resolveNpx() {
  const exeDir = path.dirname(process.execPath);
  const cliPath =
    process.platform === "win32"
      ? path.join(exeDir, "node_modules", "npm", "bin", "npx-cli.js")
      : path.join(
          exeDir,
          "..",
          "lib",
          "node_modules",
          "npm",
          "bin",
          "npx-cli.js",
        );
  if (existsSync(cliPath)) {
    return { command: process.execPath, prefix: [cliPath] };
  }
  return {
    command: process.platform === "win32" ? "npx.cmd" : "npx",
    prefix: [],
  };
}

const NPX = resolveNpx();

function usage() {
  console.log(`Установка CinePick на LG webOS TV

Использование:
  node install.mjs [IP_телевизора] [passphrase] [параметры]

Параметры:
  --ip <IP>             IPv4 телевизора (например 192.0.2.50)
  --passphrase <код>    passphrase из приложения Developer Mode на телевизоре
  --device <имя>        имя устройства в ares CLI (по умолчанию cinepick-tv)
  --no-launch           установить, но не запускать приложение
  --dry-run             показать команды, ничего не выполняя
  -h, --help            эта справка

Переменные окружения: CINEPICK_TV_IP, CINEPICK_TV_PASSPHRASE.

Перед запуском на телевизоре:
  1. Установите из LG Content Store приложение Developer Mode.
  2. Войдите в LG-аккаунт, включите Developer Mode и passphrase.
  3. Перезагрузите телевизор, откройте Developer Mode и включите Key Server.
  4. Телевизор и компьютер должны быть в одной сети.
`);
}

function parseArgs(argv) {
  const opts = {
    ip: process.env.CINEPICK_TV_IP || "",
    passphrase: process.env.CINEPICK_TV_PASSPHRASE || "",
    device: "cinepick-tv",
    launch: true,
    dryRun: false,
    help: false,
  };
  const positional = [];
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "-h" || arg === "--help") {
      opts.help = true;
    } else if (arg === "--ip") {
      opts.ip = argv[++i] || "";
    } else if (arg === "--passphrase" || arg === "--pass") {
      opts.passphrase = argv[++i] || "";
    } else if (arg === "--device") {
      opts.device = argv[++i] || "";
    } else if (arg === "--no-launch") {
      opts.launch = false;
    } else if (arg === "--dry-run") {
      opts.dryRun = true;
    } else if (arg.startsWith("--")) {
      throw new Error(`Неизвестный параметр: ${arg}`);
    } else {
      positional.push(arg);
    }
  }
  if (!opts.ip && positional[0]) opts.ip = positional[0];
  if (!opts.passphrase && positional[1]) opts.passphrase = positional[1];
  opts.ip = String(opts.ip || "").trim();
  opts.passphrase = String(opts.passphrase || "");
  opts.device = String(opts.device || "cinepick-tv").trim();
  return opts;
}

function validIPv4(value) {
  const parts = String(value || "").trim().split(".");
  if (parts.length !== 4) return false;
  return parts.every((part) => {
    if (!/^\d{1,3}$/.test(part)) return false;
    const num = Number(part);
    return num >= 0 && num <= 255;
  });
}

function ask(prompt) {
  return new Promise((resolve) => {
    const rl = readline.createInterface({
      input: process.stdin,
      output: process.stdout,
    });
    rl.question(prompt, (answer) => {
      rl.close();
      resolve(answer);
    });
  });
}

function quoteArg(value) {
  const text = String(value);
  if (/^[A-Za-z0-9_\-.:\\/=@+]+$/.test(text)) return text;
  return `"${text.replace(/"/g, '\\"')}"`;
}

function runNpx(args, options = {}) {
  const displayArgs = args.map((arg, index) => {
    if (index > 0 && args[index - 1] === "--passphrase") return "***";
    return arg;
  });
  console.log(`$ ${["npx", ...displayArgs].map(quoteArg).join(" ")}`);
  if (dryRun) return 0;
  const fullArgs = [...NPX.prefix, ...args];
  let result;
  if (NPX.command.endsWith(".cmd")) {
    // npx.cmd нельзя запустить без shell на Windows.
    result = spawnSync(NPX.command, fullArgs, {
      stdio: options.silent ? "ignore" : "inherit",
      cwd: ROOT,
      shell: true,
    });
  } else {
    result = spawnSync(NPX.command, fullArgs, {
      stdio: options.silent ? "ignore" : "inherit",
      cwd: ROOT,
    });
  }
  if (result.error) {
    if (result.error.code === "ENOENT") {
      console.error(
        "npx не найден. Запустите install.cmd (Windows) или install.sh " +
          "(macOS/Linux) — автоустановщик скачает Node.js вместе с npx.",
      );
    } else {
      console.error(`Не удалось запустить npx: ${result.error.message}`);
    }
    return 1;
  }
  return typeof result.status === "number" ? result.status : 1;
}

function aresArgs(subcommand, args) {
  return ["--yes", "-p", CLI_PACKAGE, subcommand, ...args];
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  dryRun = opts.dryRun;
  if (opts.help) {
    usage();
    return 0;
  }

  const nodeMajor = Number(process.versions.node.split(".")[0]);
  if (nodeMajor < 20) {
    console.error(
      `Нужен Node.js 20 или новее, сейчас ${process.versions.node}. ` +
        "Запустите install.cmd (Windows) или install.sh (macOS/Linux) — " +
        "автоустановщик сам скачает Node.js.",
    );
    return 1;
  }
  if (!existsSync(IPK)) {
    console.error(`Не найден ${IPK}. Положите install.mjs рядом с cinepick-tv.ipk.`);
    return 1;
  }
  if (!opts.device) {
    console.error("Имя устройства не может быть пустым.");
    return 1;
  }

  if (!opts.ip && !process.stdin.isTTY) {
    console.error("Укажите IP телевизора: node install.mjs --ip 192.0.2.50");
    return 1;
  }
  while (!validIPv4(opts.ip)) {
    if (opts.ip) {
      console.error(`Некорректный IPv4-адрес: ${opts.ip}`);
    }
    if (process.stdin.isTTY) {
      opts.ip = String(await ask("IP телевизора (например 192.0.2.50): ")).trim();
    } else {
      console.error("Укажите корректный IPv4-адрес телевизора.");
      return 1;
    }
  }
  while (!opts.passphrase) {
    if (process.stdin.isTTY) {
      opts.passphrase = String(
        await ask("Passphrase из Developer Mode на телевизоре: "),
      );
    } else {
      console.error("Укажите passphrase: --passphrase <код>");
      return 1;
    }
  }

  console.log("\nПроверьте перед установкой:");
  console.log("  • Developer Mode включён, телевизор перезагружен;");
  console.log("  • Key Server включён в Developer Mode;");
  console.log(`  • телевизор ${opts.ip} доступен с этого компьютера;`);
  console.log(`  • устанавливаем ${path.basename(IPK)}.\n`);

  // Повторный запуск не должен падать на уже добавленном устройстве.
  console.log("== Подготовка устройства ==");
  console.log("Если @webos-tools/cli ещё не скачан, npx загрузит его из npm (нужен интернет).");
  if (!opts.dryRun) {
    runNpx(
      aresArgs("ares-setup-device", ["-r", opts.device]),
      { silent: true },
    );
  }
  let code = runNpx(
    aresArgs("ares-setup-device", [
      "-a",
      opts.device,
      "-i",
      "username=prisoner",
      "-i",
      `host=${opts.ip}`,
      "-i",
      "port=9922",
    ]),
  );
  if (code !== 0) {
    console.error("\nНе удалось добавить устройство. Проверьте IP и ares CLI.");
    return code;
  }

  console.log("\n== Получение SSH-ключа телевизора ==");
  code = runNpx(
    aresArgs("ares-novacom", [
      "--device",
      opts.device,
      "--getkey",
      "--passphrase",
      opts.passphrase,
    ]),
  );
  if (code !== 0) {
    console.error(
      "\nНе удалось получить ключ. Проверьте: Developer Mode включён и " +
        "перезагружен, Key Server включён, IP и passphrase верны, " +
        "компьютер и телевизор в одной сети. Если passphrase менялся — " +
        "перезапустите установщик.",
    );
    return code;
  }

  console.log("\n== Установка CinePick ==");
  code = runNpx(
    aresArgs("ares-install", ["--device", opts.device, IPK]),
  );
  if (code !== 0) {
    console.error(
      "\nНе удалось установить приложение. Проверьте, что Developer Mode " +
        "активен, а на телевизоре достаточно места.",
    );
    return code;
  }

  if (opts.launch) {
    console.log("\n== Запуск CinePick ==");
    code = runNpx(
      aresArgs("ares-launch", ["--device", opts.device, APP_ID]),
    );
    if (code !== 0) {
      console.error(
        "\nПриложение установлено, но не запустилось автоматически. " +
          "Откройте CinePick в списке приложений на телевизоре.",
      );
    }
  }

  console.log("\nГотово. На телевизоре при первом запуске укажите адрес");
  console.log("вашего сервера CinePick, например http://192.0.2.10:8088.");
  return 0;
}

main()
  .then((code) => {
    process.exitCode = code;
  })
  .catch((err) => {
    console.error(`Ошибка: ${err instanceof Error ? err.message : err}`);
    process.exitCode = 1;
  });
