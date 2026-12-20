<?php
declare(strict_types=1);
require __DIR__ . '/JupiterWake.php';
function checkWake(bool $ok): void {
    if (!$ok) throw new Exception('Failed webhook check');
}
$secret = str_repeat('T', 36);
$qa = ['hub_mode'=>'subscribe','hub_verify_token'=>$secret,'hub_challenge'=>'00125'];
checkWake(JupiterWake::challenge($qa,$secret)==='00125');
checkWake(JupiterWake::challenge($qa,$secret.'X')===null);
checkWake(JupiterWake::challenge([], '')===null);
$time = 1830000000;
$value = ['id'=>'100','text'=>'набор!','from'=>['id'=>'32'],'media'=>['id'=>'56']];
$record = ['field'=>'comments','value'=>$value];
$entry = ['id'=>'11','time'=>$time,'changes'=>[$record]];
$encode = fn($e) => json_encode(['object'=>'instagram','entry'=>[$e]], JSON_THROW_ON_ERROR);
$body = $encode($entry);
$sig = 'sha256=' . hash_hmac('sha256', $body, $secret);
checkWake(JupiterWake::signed($body, $sig, $secret));
checkWake(!JupiterWake::signed($body.' ', $sig, $secret));
checkWake(!JupiterWake::signed($body, '', $secret));
function candidate(string $raw): bool {
    return JupiterWake::relevant($raw, '11', 1830000000);
}
checkWake(candidate($body));
checkWake(candidate('['.$body.']'));
checkWake(candidate($encode(['id'=>'11','time'=>$time*1000]+$record)));
checkWake(!candidate($encode(['time'=>0]+$entry)));
checkWake(!candidate($encode(['id'=>'22']+$entry)));
checkWake(!candidate($encode(['changes'=>[['field'=>'live_comments']+$record]]+$entry)));
foreach ([['from'=>['id'=>'11']],['parent_id'=>'123'],['text'=>'мне нужен набор'],
          ['text'=>'@НАБОР'],['text'=>'СЛОВО 1'],['text'=>'#КИТАЙ']] as $bad) {
    checkWake(!candidate($encode(['changes'=>[['value'=>$bad+$value]+$record]]+$entry)));
}
$file = tempnam(sys_get_temp_dir(), 'wake');
$count = 0;
$send = function() use (&$count) { ++$count; return true; };
checkWake(JupiterWake::wake($file, $time, $send));
checkWake(JupiterWake::wake($file, $time+8, $send));
checkWake($count === 1);
checkWake(!JupiterWake::wake($file, $time+15, fn() => false));
checkWake(JupiterWake::wake($file, $time+16, $send));
checkWake($count === 2);
unlink($file);
echo "Offline webhook checks OK\n";
