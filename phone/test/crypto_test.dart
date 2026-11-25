// ADP crypto against the Python package (tools/test_phone_crypto.py runs this twice around its own checks):
//   STEP=make   -> test/fixtures/dart_out.json: a key, a signature, a pairing code, the PKCS#8 PEM
//   STEP=check  <- test/fixtures/py_out.json: certificates Python issued for that key
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:aurora_phone/adp/crypto.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  final step = Platform.environment['STEP'] ?? 'make';
  final dir = Directory('test/fixtures')..createSync(recursive: true);

  test('frame and code are the documented bytes', () {
    expect(frame(['ab', 'c']), isNot(equals(frame(['a', 'bc']))));
    expect(frame([1]), equals(Uint8List.fromList([0, 0, 0, 8, 0, 0, 0, 0, 0, 0, 0, 1])));
    expect(b64(unb64('AQID')), 'AQID');
  });

  if (step == 'make') {
    test('make', () {
      final k = DeviceKey.generate();
      final again = DeviceKey.fromD(k.d);
      expect(again.publicDer, equals(k.publicDer));
      final ca = List<int>.generate(40, (i) => i), nd = List<int>.filled(16, 7), nh = List<int>.filled(16, 9);
      File('${dir.path}/dart_out.json').writeAsStringSync(jsonEncode({
        'spki': b64(k.publicDer),
        'sig': b64(k.sign(['adp-v1-poll', 'pair-1', 29530000])),
        'code': pairingCode(ca, k.publicDer, nd, nh),
        'pem': k.privatePem,
        'd': b64(k.d),
      }));
    });
  } else {
    test('check', () {
      final py = jsonDecode(File('${dir.path}/py_out.json').readAsStringSync()) as Map;
      final ca = Cert.fromDer(unb64(py['ca']));
      final cert = Cert.fromDer(unb64(py['cert']));
      final other = Cert.fromDer(unb64(py['other_ca']));
      final mine = jsonDecode(File('${dir.path}/dart_out.json').readAsStringSync()) as Map;
      expect(b64(cert.spki), mine['spki'], reason: 'the certificate carries this key');
      expect(cert.issuedBy(ca), isTrue, reason: 'issued by the hub CA');
      expect(cert.issuedBy(other), isFalse, reason: 'not by another CA');
      expect(cert.issuedBy(ca, at: DateTime.utc(2000)), isFalse, reason: 'not valid in 2000');
      expect(Cert.fromDer(unb64(py['server'])).issuedBy(ca), isTrue, reason: 'the hub server cert');
    });
  }
}
