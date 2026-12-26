import argparse, json, time, uuid, urllib.request, signal, math


def rpc(base, method, payload):
    req = urllib.request.Request(base.rstrip('/') + '/rpc/aimdk.protocol.' + method,
                                 json.dumps(payload).encode(), {'Content-Type':'application/json'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=3) as r:
        result = json.load(r)
    if not isinstance(result, dict):
        raise RuntimeError('Invalid response')
    if str(result.get('header', {}).get('code', 0)) != '0':
        raise RuntimeError(str(result))
    return result


def demo(a, call=rpc, sleep=time.sleep):
    if not a.execute:
        print('DRY RUN: list motions -> validate approved wave -> speak -> wave once -> restore pose')
        return
    if not (a.authorized and a.ready and a.resource and a.tts and a.motion and ((a.wave_id and a.wave_path) or a.auto_wave)):
        raise RuntimeError('Explicit authorization, operator readiness and approved configuration required')
    resources = call(a.resource, 'ResourceService/GetResourceList', {'resource_type':'RESOURCE_TYPE_MOTION'})
    if a.auto_wave:
        candidates = [
    r for r in resources["resources"]
    if r.get("resource_type") == "RESOURCE_TYPE_MOTION"
    and r.get("motion_extra_info", {})
         .get("display_name", {})
         .get("en_US", "").lower() == "thumbs up"
]
        if not candidates:
            raise RuntimeError('No wave candidates found; ask operator for resource details')
        for i, r in enumerate(candidates, 1):
            print(i, r.get('resource_id'), r.get('resource_path'), r.get('duration'))
        choice = int(input('Operator: select verified safe upper-body wave number (0 to cancel): '))
        if not 1 <= choice <= len(candidates):
            raise RuntimeError('Selection cancelled or invalid')
        selected = candidates[choice - 1]
        a.wave_id = str(selected['resource_id'])
        a.wave_path = selected['resource_path']
        if input('Confirm native balance active, clear area, exclusive control and approved motion (type YES): ') != 'YES':
            raise RuntimeError('Operator confirmation missing')
    matches = [r for r in resources['resources'] if str(r.get('resource_id')) == a.wave_id and r.get('resource_path') == a.wave_path and r.get('resource_type') in (1, 'RESOURCE_TYPE_MOTION')]
    if len(matches) != 1 or not a.wave_path.startswith('/'):
        raise RuntimeError('Approved motion not uniquely found')
    duration = float(matches[0]['duration'])
    if not math.isfinite(duration) or not 0 < duration <= 15000:
        raise RuntimeError('Invalid or excessive motion duration')
    trace = uuid.uuid4().hex
    speech_attempted = motion_attempted = False
    command = dict(motion_id=a.wave_path, duration_ms=math.ceil(duration), cmd_end=True, cmd_pause=False, cmd_reset=False, cmd_repeat=False)
    try:
        speech_attempted = True
        response = call(a.tts, 'TTSService/PlayTTS', dict(text="Cool! That's awesome!", priority_level='INTERACTION_L6', domain='hello_wave', trace_id=trace, is_interrupted=False))
        trace = response.get('trace_id') or trace
        if response.get('is_success', response.get('is_sucess')) is not True:
            raise RuntimeError('TTS rejected')
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            status = call(a.tts, 'TTSService/GetAudioStatus', {'trace_id':trace})['tts_status']['tts_status']
            if status == 'TTSStatusType_Playing':
                break
            if status in ('TTSStatusType_Stop','TTSStatusType_Error','TTSStatusType_End'):
                raise RuntimeError('Speech stopped before wave')
            sleep(.1)
        else:
            raise TimeoutError('Speech start not observed')
        motion_attempted = True
        if call(a.motion, 'MotionCommandService/SendMotionCommand', command).get('state') != 'CommonState_SUCCESS':
            raise RuntimeError('Motion rejected')
        sleep(duration / 1000 + 1)
        print('Wave request accepted; operator must verify completion and resting pose.')
    except BaseException:
        # Never retry a play request after ambiguous delivery. Reset only under
        # the operator-approved exclusive motion session.
        for attempted, base, method, body in [
            (motion_attempted, a.motion, 'MotionCommandService/SendMotionCommand', dict(command, cmd_reset=True)),
            (speech_attempted, a.tts, 'TTSService/StopTTSTraceId', {'trace_id':trace})]:
            if attempted:
                try:
                    result = call(base, method, body)
                    if method.startswith('Motion') and result.get('state') != 'CommonState_SUCCESS':
                        raise RuntimeError('Reset rejected')
                except BaseException as e:
                    print('Cleanup uncertain; operator must intervene:', e)
        raise


def parser():
    p = argparse.ArgumentParser()
    for name in ('resource','tts','motion','wave-id','wave-path'):
        p.add_argument('--'+name)
    for name in ('execute','authorized','ready','auto-wave'):
        p.add_argument('--'+name, action='store_true')
    return p

if __name__ == '__main__':
    def cancel(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, cancel)
    try:
        demo(parser().parse_args())
    except (Exception, KeyboardInterrupt) as e:
        print('Aborted:', repr(e))
        raise SystemExit(1)
