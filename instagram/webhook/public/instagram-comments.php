<?php
declare(strict_types=1);

// Public entry point. The configuration, code and lock directory live OUTSIDE the web root.
ini_set('display_errors', '0');
header('Content-Type: text/plain; charset=UTF-8');
header('Cache-Control: no-store');
function finishWake(int $code, string $text = ''): never {
    http_response_code($code);
    echo $text;
    exit;
}
try {
    $root = realpath((string)($_SERVER['DOCUMENT_ROOT'] ?? ''));
    if (!$root || !str_starts_with(__FILE__, $root . '/')) {
        finishWake(503);
    }
    $dir = dirname($root) . '/jupiter-instagram-private';
    if (!is_file($dir . '/config.php') || !is_file($dir . '/JupiterWake.php')) {
        finishWake(503);
    }
    require_once $dir . '/JupiterWake.php';
    $cfg = require $dir . '/config.php';
    if (!is_array($cfg) || !preg_match('/\A[1-9][0-9]{0,30}\z/', $cfg['account_id'] ?? '')
        || strlen($cfg['app_secret'] ?? '') < 24 || strlen($cfg['verify_token'] ?? '') < 32
        || strlen($cfg['actions_token'] ?? '') < 24 || !is_writable($dir)
        || !function_exists('curl_init')) {
        finishWake(503);
    }
    $method = $_SERVER['REQUEST_METHOD'];
    if ($method === 'GET') {
        $challenge = JupiterWake::challenge($_GET, $cfg['verify_token']);
        if ($challenge === null) {
            finishWake(403);
        }
        finishWake(200, $challenge);
    }
    if ($method !== 'POST') {
        finishWake(405);
    }
    $raw = file_get_contents('php://input', false, null, 0, 1048577);
    if (!is_string($raw) || !JupiterWake::signed($raw, $_SERVER['HTTP_X_HUB_SIGNATURE_256'] ?? '', $cfg['app_secret'])) {
        finishWake(403);
    }
    $now = time();
    if (!JupiterWake::relevant($raw, $cfg['account_id'], $now)) {
        finishWake(200, 'OK');
    }
    $ok = JupiterWake::wake($dir . '/last-wake', $now,
        static fn(): bool => JupiterWake::dispatch($cfg['actions_token']));
    finishWake($ok ? 200 : 503, $ok ? 'OK' : '');
} catch (Throwable) {
    finishWake(503);
}
