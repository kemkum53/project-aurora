// ADP v1 crypto on the phone (docs/adp-v1.md §3, §5), the same bytes as packages/adp/adp/crypto.py:
// P-256 device key, framed ECDSA-SHA256 signatures (DER), the six-digit pairing code, and checking that a
// certificate was issued by the hub's pinned authority (by signature, not by host name: the hub moves between
// its LAN address and Tailscale).

import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:asn1lib/asn1lib.dart';
import 'package:pointycastle/export.dart';

final ECDomainParameters _p256 = ECCurve_secp256r1();
const _oidEcPublicKey = '1.2.840.10045.2.1';
const _oidP256 = '1.2.840.10045.3.1.7';

// framing and encodings ---------------------------------------------------------------------------------------

/// Every part prefixed with its length (4 bytes, big endian); strings as UTF-8, ints as 8-byte signed.
Uint8List frame(List<Object> parts) {
  final out = BytesBuilder();
  for (final p in parts) {
    Uint8List b;
    if (p is String) {
      b = Uint8List.fromList(utf8.encode(p));
    } else if (p is int) {
      b = Uint8List(8)..buffer.asByteData().setInt64(0, p);
    } else if (p is Uint8List) {
      b = p;
    } else if (p is List<int>) {
      b = Uint8List.fromList(p);
    } else {
      throw ArgumentError('cannot frame ${p.runtimeType}');
    }
    out.add(Uint8List(4)..buffer.asByteData().setUint32(0, b.length));
    out.add(b);
  }
  return out.toBytes();
}

String b64(List<int> data) => base64Url.encode(data).replaceAll('=', '');

Uint8List unb64(String text) => base64Url.decode(text + '=' * ((4 - text.length % 4) % 4));

Uint8List sha256(List<int> data) => SHA256Digest().process(Uint8List.fromList(data));

SecureRandom _random() {
  final r = FortunaRandom();
  final seed = Random.secure();
  r.seed(KeyParameter(Uint8List.fromList(List.generate(32, (_) => seed.nextInt(256)))));
  return r;
}

Uint8List randomBytes(int n) {
  final r = Random.secure();
  return Uint8List.fromList(List.generate(n, (_) => r.nextInt(256)));
}

Uint8List _int32(BigInt v) {
  final out = Uint8List(32);
  var x = v;
  for (var i = 31; i >= 0; i--) {
    out[i] = (x & BigInt.from(0xff)).toInt();
    x = x >> 8;
  }
  return out;
}

BigInt _bigint(List<int> bytes) => bytes.fold(BigInt.zero, (a, b) => (a << 8) | BigInt.from(b));

String _pem(String label, List<int> der) {
  final body = base64.encode(der);
  final lines = [for (var i = 0; i < body.length; i += 64) body.substring(i, min(i + 64, body.length))];
  return '-----BEGIN $label-----\n${lines.join('\n')}\n-----END $label-----\n';
}

// the device key ----------------------------------------------------------------------------------------------

class DeviceKey {
  final ECPrivateKey private;
  final ECPublicKey public;
  DeviceKey(this.private, this.public);

  static DeviceKey generate() {
    final gen = ECKeyGenerator()..init(ParametersWithRandom(ECKeyGeneratorParameters(_p256), _random()));
    final pair = gen.generateKeyPair();
    return DeviceKey(pair.privateKey, pair.publicKey);
  }

  /// From the 32-byte private scalar kept in the phone's secure storage.
  static DeviceKey fromD(Uint8List d) {
    final priv = ECPrivateKey(_bigint(d), _p256);
    return DeviceKey(priv, ECPublicKey(_p256.G * priv.d, _p256));
  }

  Uint8List get d => _int32(private.d!);

  /// SubjectPublicKeyInfo DER (what the hub sees and the pairing code covers).
  Uint8List get publicDer => spkiDer(public);

  /// PKCS#8 PEM, for the TLS client certificate.
  String get privatePem {
    final ecKey = ASN1Sequence()
      ..add(ASN1Integer(BigInt.one))
      ..add(ASN1OctetString(d))
      ..add(ASN1Object.preEncoded(0xa1, ASN1BitString(_point(public)).encodedBytes));
    final info = ASN1Sequence()
      ..add(ASN1Integer(BigInt.zero))
      ..add(ASN1Sequence()
        ..add(ASN1ObjectIdentifier.fromComponentString(_oidEcPublicKey))
        ..add(ASN1ObjectIdentifier.fromComponentString(_oidP256)))
      ..add(ASN1OctetString(ecKey.encodedBytes));
    return _pem('PRIVATE KEY', info.encodedBytes);
  }

  /// ECDSA-SHA256 over frame(parts), DER-encoded (r, s), as Python's cryptography makes and checks it.
  Uint8List sign(List<Object> parts) {
    final signer = ECDSASigner(SHA256Digest(), HMac(SHA256Digest(), 64))
      ..init(true, PrivateKeyParameter<ECPrivateKey>(private));
    final sig = signer.generateSignature(frame(parts)) as ECSignature;
    final s = sig.s > (_p256.n >> 1) ? _p256.n - sig.s : sig.s;      // low-S, accepted everywhere
    final seq = ASN1Sequence()
      ..add(ASN1Integer(sig.r))
      ..add(ASN1Integer(s));
    return seq.encodedBytes;
  }
}

Uint8List _point(ECPublicKey k) => k.Q!.getEncoded(false);

Uint8List spkiDer(ECPublicKey k) {
  final seq = ASN1Sequence()
    ..add(ASN1Sequence()
      ..add(ASN1ObjectIdentifier.fromComponentString(_oidEcPublicKey))
      ..add(ASN1ObjectIdentifier.fromComponentString(_oidP256)))
    ..add(ASN1BitString(_point(k)));
  return seq.encodedBytes;
}

// certificates ------------------------------------------------------------------------------------------------

String certPem(List<int> der) => _pem('CERTIFICATE', der);

class Cert {
  final Uint8List der;
  final Uint8List tbs;
  final Uint8List signature;
  final Uint8List spki;
  final DateTime notBefore, notAfter;
  Cert._(this.der, this.tbs, this.signature, this.spki, this.notBefore, this.notAfter);

  factory Cert.fromDer(List<int> der) {
    final bytes = Uint8List.fromList(der);
    final top = ASN1Parser(bytes).nextObject() as ASN1Sequence;
    final tbsSeq = top.elements[0] as ASN1Sequence;
    final sig = (top.elements[2] as ASN1BitString).contentBytes();
    var i = 0;
    if (tbsSeq.elements[0].tag == 0xa0) i = 1;              // [0] version
    // serial, signature algorithm, issuer, validity, subject, subjectPublicKeyInfo
    final validity = tbsSeq.elements[i + 3] as ASN1Sequence;
    final spki = tbsSeq.elements[i + 5].encodedBytes;
    return Cert._(bytes, tbsSeq.encodedBytes, sig, spki, _time(validity.elements[0]),
        _time(validity.elements[1]));
  }

  ECPublicKey get publicKey {
    final seq = ASN1Parser(spki).nextObject() as ASN1Sequence;
    final point = (seq.elements[1] as ASN1BitString).contentBytes();
    return ECPublicKey(_p256.curve.decodePoint(point), _p256);
  }

  /// True when `ca` signed this certificate (ECDSA-SHA256) and it is valid now.
  bool issuedBy(Cert ca, {DateTime? at}) {
    final now = at ?? DateTime.now().toUtc();
    if (now.isBefore(notBefore) || now.isAfter(notAfter)) return false;
    try {
      final seq = ASN1Parser(signature).nextObject() as ASN1Sequence;
      final r = (seq.elements[0] as ASN1Integer).valueAsBigInteger;
      final s = (seq.elements[1] as ASN1Integer).valueAsBigInteger;
      final v = ECDSASigner(SHA256Digest())..init(false, PublicKeyParameter<ECPublicKey>(ca.publicKey));
      return v.verifySignature(tbs, ECSignature(r, s));
    } catch (_) {
      return false;
    }
  }
}

DateTime _time(ASN1Object o) {
  final s = ascii.decode(o.valueBytes());
  if (o.tag == 0x17) {                                       // UTCTime YYMMDDHHMMSSZ
    final y = int.parse(s.substring(0, 2));
    return DateTime.utc(y < 50 ? 2000 + y : 1900 + y, int.parse(s.substring(2, 4)), int.parse(s.substring(4, 6)),
        int.parse(s.substring(6, 8)), int.parse(s.substring(8, 10)), int.parse(s.substring(10, 12)));
  }
  return DateTime.utc(int.parse(s.substring(0, 4)), int.parse(s.substring(4, 6)), int.parse(s.substring(6, 8)),
      int.parse(s.substring(8, 10)), int.parse(s.substring(10, 12)), int.parse(s.substring(12, 14)));
}

/// The six digits both screens show (§5).
String pairingCode(List<int> hubCaDer, List<int> devicePublicDer, List<int> nonceDevice, List<int> nonceHub) {
  final digest = sha256(frame(['adp-v1-sas', hubCaDer, devicePublicDer, nonceDevice, nonceHub]));
  return (_bigint(digest) % BigInt.from(1000000)).toString().padLeft(6, '0');
}
