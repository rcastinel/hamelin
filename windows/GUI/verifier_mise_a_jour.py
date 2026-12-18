"""Compare ce projet à la version de référence (17-12-2026, test de bout en bout).

    python verifier_mise_a_jour.py      (à lancer depuis le dossier racine du projet)

Liste les fichiers manquants et ceux dont le contenu diffère (fins de ligne Windows ignorées).
Un fichier "différent" peut être une ancienne version OU une modification faite par toi.
"""
import hashlib
from pathlib import Path

MANIFEST = {
    "README.md": "63ceef3ca81842b58238182066de5f0b77e5536ce37d37aac704b144632ed49c",
    "arduino/latency_test/latency_test.ino": "9f33f73befa1ed9b025ad9585dc2e87048f239a8ebd9aae5a8c02078e99a817d",
    "arduino/stim_buzzer/stim_buzzer.ino": "2b5ac7d45e4171ae815f8f2732eebf0f090d683dba6ec38d79f4bb2ce3fb308c",
    "calibration/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "calibration/arena.py": "a1a4207edbee4ee6678f7abb760cf23c8adcb90dea7908235f5d48377c4c8a97",
    "calibration/intrinsics.py": "2cce1b4481113e576fdf3628648fcbc1816fdf435320e10510d1dfd31b795fba",
    "calibration/targets.py": "ac8bf21066756f433ecceaaf53fee828d2db8a0a1af1b0d49502ccee8fd8bced",
    "camera/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "camera/cameraDiscovery.py": "c85eba09ff67fb3c0297c90aa19f0a20be228e1fe8da6d9c5b8925f32e94c336",
    "camera/cameraProperties.py": "d0456688c1c2c4c5802227fa017d8cbc0266801a822904f23ad8ee03435dbe09",
    "camera/cameraProtocol.py": "b8df180f34739fbd791eeae3745d5b24cb9ba60ee2d497a079804254c7e44454",
    "camera/fakeCamera.py": "1867bd7d4376cff80ca435a8f554aad1caf2b64c02ff1d47a0a86f40045489b4",
    "camera/usbCameraInterface.py": "bc2e44b6b461b7341aaf456b70ee004192c1821161b2604a1a18d37f1f354dd2",
    "closedloop/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "closedloop/decision.py": "488ce69c5029eb1db33eb0b05960cee371f6b65ceca1faa68970afc9a177a898",
    "closedloop/engine.py": "0a80e4065c18c75cee298020c0b591bf656f441fb26a28637ea28e643d34e2df",
    "closedloop/expressions.py": "4e20425f698cdee685f095cc11abc514241043a9903848889cced92bdca703b4",
    "closedloop/oneEuro.py": "13c9adbb5d2144a58ccf4c7a17aa1712f24a0b5f61b4473dc1222aa1ea7fc6d4",
    "closedloop/rules.py": "a243d004f4489d00aa178b8b8154dd81299b3c35ef2fa598f56d875e612d65be",
    "config.py": "9f4c0642a8259606f4bb53205e3f6c9ed0d9906ffc265e344fc8b75ff00ebdb2",
    "core/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "core/appState.py": "afb12fb0d0b935e5d7b8ac85be1f82c56dac29397e3cf72f27850ef5f752348a",
    "core/areaGeometry.py": "e6e033eeaa9d34093bf26a71ebe478b047573959229c2b905e789fdf58f532bc",
    "core/endToEndAnalysis.py": "65fa743333c4a9cda5c1cf3b2fa1888f3802c965a8a50a1f0e825258965d50ed",
    "core/eventBus.py": "7bb55c17f0d610d2ae2305ab58de15db2985b95bdef49b086b3f7f46dae5d323",
    "core/jsonStore.py": "3f2071415ead9a5a82f74e8de7d3d894f9d42e6ca67473433fe886c69a940b9c",
    "core/models.py": "17886e421d6baab9609d2723b4e47eff52236eb6cac9f7a374bf54714d47b515",
    "core/recordingController.py": "d4d0171d4781b0f6ba5d597f6a50e9fc278f2425321653a181b6b2ba96aa8b09",
    "core/session.py": "abd9cf00bc1e5ef0a2d773142cf086930e62ec8e70c43412a438be38b4d53e61",
    "devices/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "devices/driverApi.py": "aee63df0943e4ddd885bdd93adadbf145277b362c622b895de0d225c60125a89",
    "devices/drivers/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "devices/drivers/fakeStimulator.py": "48e0877cd518ccb45b05a780330b8435489639c006f004a71d425863c28338d7",
    "devices/drivers/stg5.py": "3abcf860732bd49d4320ed6eb39222a3f8cf502d33930a6c3132cac68c53709e",
    "gui/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "gui/dialogs/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "gui/dialogs/animalDialog.py": "2e020aeb6b112f406a5e8e5b9b448f1588afa4854499a4b0ddda0a2b564a1d6f",
    "gui/dialogs/areasDialog.py": "9809b50eff48c7f3c43041af9e5ce786e114cc80e041bbb3cab795bbf468008a",
    "gui/dialogs/calibrationDialog.py": "14d68765e182aabcb9709cf1409ab4c8cd62a8f61f71abc492d8529a9d70186e",
    "gui/dialogs/cameraSelectDialog.py": "61c9ee4148beab5e9ce0234987cd6d088cf837ef970338ce7bd34395b29e3822",
    "gui/dialogs/cameraSettingsDialog.py": "9071459d058a41497d7b73444563d98b757f2c023f18c940e090950e0707d667",
    "gui/dialogs/devicesDialog.py": "7298c87aa17ab819c6a0886005c9c5931ee9442e780e289bea971c8224181cca",
    "gui/dialogs/endToEndTestDialog.py": "ee79874bc166e0cd22b81c1fd32b9cd24f2be3018a5fbf5e7018e03b2e28c0ff",
    "gui/dialogs/latencyTestDialog.py": "53f02890e7853ca1cab7d6c6bd81082ce0e5217b11e289846e4920b07ab0a5ca",
    "gui/dialogs/metadataDialog.py": "075e4ab93cbc9fee61fbd0b34b21b46eb5db319af4e4e8338d5306fa385ddf1a",
    "gui/dialogs/modelDialog.py": "a6ccc98be5fb43d988ecf9827deb0cafbd025b322f706c6aa683e7a756679f7a",
    "gui/dialogs/recordingDialog.py": "5c341a15a80294332ee4f532a144f0c4c94e61f499ac9d703d962430846b6e25",
    "gui/dialogs/ruleEditorDialog.py": "dc295a1807359c763339a200d81a1bca3495fb63817e7086a782ec39dbbb459f",
    "gui/dialogs/rulesDialog.py": "411090091953754c6e92471519e952cfcaac3aae474dd494520f3a718469c6fd",
    "gui/dialogs/testWidgets.py": "9db526f0eadabd2a650f6adcae1f6db708bf779286dc4cb18010fcb79ab3192e",
    "gui/mainWindow.py": "945223e635ccce1da502ec2ddb0cd837d7834a6f872912b095da175c1955ad5c",
    "gui/overlays.py": "4eb323ab279e1843eb5c5037eb3780552820c164793b1d3fbc6471b696680003",
    "gui/pointPicker.py": "28a7aed97f54600b9bb20fa960f93e9c74db406bc1ce87772b8108613014cfce",
    "gui/signalBand.py": "4c661dbc4b26536fcbf650df9ae1c73dcc42703e61395d421cbd9986725d23ce",
    "gui/tclSetup.py": "409aa364047843a927768ba19daae87c74296dcdc4541bbe0c8c5653899dd57c",
    "gui/videoView.py": "6b8fdcc8c5a2817b3bba735ce5bed811eba2da19629e1f635bec76f221581c32",
    "gui/widgets.py": "52120f39791e06e4534ba4a62abada68e24d2fcea264eb5bc95a9f4198c610b0",
    "inference/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "inference/poseEstimators.py": "eac104de0bd0a1c7d3a755635c555408b0b8fd72e004327d25848bcb140cd10f",
    "ipc/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "ipc/sharedRing.py": "95bf899b1837cd272fb8cdf15afe7d2156a988c10a7eaa01d0e370766227a756",
    "main.py": "d4deb5d74992fd72a82b82e0788681b55f974b8a515de2870117fe069cc21c46",
    "processes/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "processes/acquisitionProcess.py": "7faf3c4ff3eb02895c12e2f741b63df9365eb25f76da8df06dbbab4c73389dee",
    "processes/closedLoopProcess.py": "1df970faa1055e947138e0b9a230ba3f92c98d7d5f1365ec0633116f5c8494ad",
    "processes/deviceProcess.py": "73021db20d4bc8d941ba38816ec3acf53048949bf712f44735bb2879cceefbde",
    "processes/endToEndTestProcess.py": "8f6938fd0ca1b9c33cc77c615ad82fae54e0e2bd245494fb138f7ca1e22cd7d1",
    "processes/latencyTestLog.py": "73bcc052e592b2466151387b0827919a25b430190af9e864ac32e105fca9f467",
    "processes/latencyTestProcess.py": "a8e486761a084f7a81fd80f191c5c55cbe13d22b187003cd07ea5b56d609d82c",
    "processes/priority.py": "27f10d3c407e5d1283446a95c1649a49a19b13e6aba6a230ad5dc3b05351de3a",
    "processes/processManager.py": "5d94dfd50e624ec89ec9aa5cd74c435a95fd6774540df28a43aa4e4184274cab",
    "processes/recorderProcess.py": "71551624ad1b72817de3a63783e65effe8f93cd148156bfca10d0b787b9987b8",
    "processes/videoRecording.py": "4cfdf8ec952c94b9c8058a26ecc848c57b9bdae4f24869dccd621b806a3400b2",
    "requirements.txt": "45d9d2329b78d28fe8d955c9f4357d8c927788cac2af743a0a29e07f77092390"
}

missing = [f for f in MANIFEST if not Path(f).is_file()]
different = [f for f in MANIFEST if Path(f).is_file()
             and hashlib.sha256(Path(f).read_bytes().replace(b"\r\n", b"\n")).hexdigest() != MANIFEST[f]]
print(f"{len(MANIFEST)} fichiers de référence")
print("Manquants :", *missing, sep="\n  ") if missing else print("Manquants : aucun")
print("Différents :", *different, sep="\n  ") if different else print("Différents : aucun")
if not missing and not different:
    print("Tout est à jour.")
