<?php
declare(strict_types=1);

// Signed Meta notifications can request a fresh check. They never supply a recipient or message.
final class JupiterWake
{
    public static function challenge(array $query, string $verify): ?string
    {
        $provided = $query['hub_verify_token'] ?? null;
        $nonce = $query['hub_challenge'] ?? null;
        if (($query['hub_mode'] ?? '') !== 'subscribe' || !is_string($provided)
            || strlen($verify) < 32 || !hash_equals($verify, $provided)
            || !is_string($nonce) || !preg_match('/\A[0-9]{1,100}\z/', $nonce)) {
            return null;
        }
        return $nonce;
    }

    public static function signed(string $body, string $signature, string $secret): bool
    {
        return strlen($secret) >= 24 && strlen($body) <= 1048576
            && hash_equals('sha256=' . hash_hmac('sha256', $body, $secret), $signature);
    }

    public static function relevant(string $body, string $account, int $now): bool
    {
        $data = json_decode($body, true, 32, JSON_BIGINT_AS_STRING);
        if (!is_array($data) || !preg_match('/\A[1-9][0-9]{0,30}\z/', $account)) {
            return false;
        }
        foreach (array_is_list($data) ? $data : [$data] as $object) {
            if (($object['object'] ?? null) !== 'instagram' || !is_array($object['entry'] ?? null)) {
                continue;
            }
            foreach ($object['entry'] as $entry) {
                if (!is_array($entry) || (string)($entry['id'] ?? '') !== $account) {
                    continue;
                }
                $when = (int)($entry['time'] ?? 0);
                if ($when > 9999999999) {
                    $when = intdiv($when, 1000);
                }
                if ($when > $now + 90 || $when < $now - 600) {
                    continue;
                }
                $changes = $entry['changes'] ?? [$entry];
                if (!is_array($changes)) {
                    continue;
                }
                foreach ($changes as $change) {
                    if (($change['field'] ?? '') !== 'comments') {
                        continue;
                    }
                    $value = $change['value'] ?? null;
                    if (!is_array($value) || !empty($value['parent_id'])) {
                        continue;
                    }
                    $user = (string)($value['from']['id'] ?? '');
                    $comment = (string)($value['id'] ?? $value['comment_id'] ?? '');
                    $text = $value['text'] ?? null;
                    if ($user === $account || !ctype_digit($user) || !ctype_digit($comment)
                        || !is_string($text) || strlen($text) > 640 || strpbrk($text, '@#_') !== false) {
                        continue;
                    }
                    if (preg_match('/\A[\s\p{P}\p{S}\x{FE0F}\x{200D}]*[А-ЯЁа-яё]{3,24}[\s\p{P}\p{S}\x{FE0F}\x{200D}]*\z/u', $text)) {
                        return true;
                    }
                }
            }
        }
        return false;
    }

    public static function dispatch(string $token): bool
    {
        if (!function_exists('curl_init') || strlen($token) < 24 || preg_match('/\s/', $token)) {
            return false;
        }
        $url = 'https://api.github.com/repos/emil999/jupiter-news/actions/workflows/instagram-private-replies.yml/dispatches';
        $curl = curl_init($url);
        curl_setopt_array($curl, [
            CURLOPT_POST => true,
            CURLOPT_POSTFIELDS => '{"ref":"main","inputs":{"mode":"poll"}}',
            CURLOPT_USERAGENT => 'Jupiter-Instagram-Wake',
            CURLOPT_HTTPHEADER => [
                'Accept: application/vnd.github+json',
                'Content-Type: application/json',
                'Authorization: Bearer ' . $token,
            ],
            CURLOPT_CONNECTTIMEOUT => 3,
            CURLOPT_TIMEOUT => 6,
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_FOLLOWLOCATION => false,
            CURLOPT_SSL_VERIFYPEER => true,
            CURLOPT_SSL_VERIFYHOST => 2,
        ]);
        $answer = curl_exec($curl);
        $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
        return $answer !== false && in_array($status, [200, 201, 202, 204], true);
    }

    // Only the time of the last wake-up is stored. The workflow re-reads Instagram.
    public static function wake(string $path, int $now, callable $send): bool
    {
        $lock = fopen($path, 'c+');
        if (!$lock) {
            return false;
        }
        try {
            if (!flock($lock, LOCK_EX)) {
                return false;
            }
            $last = (int)fread($lock, 32);
            if ($last && $now >= $last && $now - $last < 12) {
                return true;
            }
            if (!$send()) {
                return false;
            }
            if (!rewind($lock) || !ftruncate($lock, 0) || fwrite($lock, (string)$now) === false) {
                return false;
            }
            return fflush($lock);
        } finally {
            fclose($lock);
        }
    }
}
