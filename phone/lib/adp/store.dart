// Where the phone keeps its ADP identity: the device key and certificates in the platform's secure storage
// (iOS Keychain, Android Keystore-backed), the rest in it too (it is small). docs/adp-v1.md §3 "Key storage".

import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'crypto.dart';
import 'device.dart';

class Store {
  final FlutterSecureStorage _s = const FlutterSecureStorage(
    iOptions: IOSOptions(accessibility: KeychainAccessibility.first_unlock_this_device),
  );
  DeviceKey? _key;

  /// The device key, made once; it stays when the phone is unpaired (a new pairing uses it again).
  Future<DeviceKey> deviceKey() async {
    if (_key != null) return _key!;
    final d = await _s.read(key: 'device.d');
    if (d != null) return _key = DeviceKey.fromD(unb64(d));
    final k = DeviceKey.generate();
    await _s.write(key: 'device.d', value: b64(k.d));
    return _key = k;
  }

  Future<void> saveIdentity(Identity id) => _s.write(
      key: 'identity',
      value: jsonEncode({
        'device_id': id.deviceId,
        'hub_name': id.hubName,
        'hub_addr': id.hubAddr,
        'scopes': id.scopes,
        'cert': b64(id.cert.der),
        'hub_ca': b64(id.hubCa.der),
      }));

  Future<Identity?> loadIdentity() async {
    final raw = await _s.read(key: 'identity');
    if (raw == null) return null;
    final m = jsonDecode(raw) as Map<String, dynamic>;
    return Identity(m['device_id'], m['hub_name'] ?? 'Aurora', m['hub_addr'], List<String>.from(m['scopes'] ?? []),
        Cert.fromDer(unb64(m['cert'])), Cert.fromDer(unb64(m['hub_ca'])));
  }

  Future<void> forgetIdentity() => _s.delete(key: 'identity');
}
