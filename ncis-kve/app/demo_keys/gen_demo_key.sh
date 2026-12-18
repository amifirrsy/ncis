#!/usr/bin/env bash
# Генерация ТЕСТОВОГО ключа и тестового корневого сертификата для демо-стенда NCIS-KVE.
#
# ВНИМАНИЕ: это не ключ НУЦ РК и не средство криптографической защиты!
# Ключ используется только на демо-стенде, чтобы показать реальный вызов
# NCANode /cms/sign и /cms/verify. В промышленной эксплуатации закрытые ключи
# пользователей на сервере не хранятся: подпись выполняется на устройстве
# (NCALayer / eGov Mobile), сервер только проверяет CMS через NCANode.
#
# Запуск:  ./gen_demo_key.sh   (требуется openssl)
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

P12_PASS="${NCANODE_DEMO_KEY_PASSWORD:-ncis-kve-demo}"
ALIAS="${NCANODE_DEMO_KEY_ALIAS:-ncis-kve-demo}"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

cat > "$TMP/ca.cnf" <<'EOF'
[req]
distinguished_name = dn
x509_extensions = v3_ca
prompt = no

[dn]
C = KZ
O = NCIS-KVE Demo
OU = TEST ONLY - NOT A REAL ECP KEY
CN = NCIS-KVE Demo Root CA (TEST ONLY)

[v3_ca]
basicConstraints = critical,CA:TRUE
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
EOF

cat > "$TMP/signer.cnf" <<'EOF'
[req]
distinguished_name = dn
prompt = no

[dn]
C = KZ
O = NCIS-KVE Demo
OU = TEST ONLY - NOT A REAL ECP KEY
CN = NCIS-KVE Demo Signer (TEST ONLY)
EOF

cat > "$TMP/signer_ext.cnf" <<'EOF'
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature,nonRepudiation
extendedKeyUsage = codeSigning
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
EOF

openssl genrsa -out "$TMP/ca.key" 2048 >/dev/null 2>&1
openssl req -x509 -new -key "$TMP/ca.key" -sha256 -days 3650 -config "$TMP/ca.cnf" -out "$DIR/demo_ca.crt" >/dev/null 2>&1

openssl genrsa -out "$TMP/signer.key" 2048 >/dev/null 2>&1
openssl req -new -key "$TMP/signer.key" -config "$TMP/signer.cnf" -out "$TMP/signer.csr" >/dev/null 2>&1
openssl x509 -req -in "$TMP/signer.csr" -CA "$DIR/demo_ca.crt" -CAkey "$TMP/ca.key" -CAcreateserial \
  -out "$DIR/demo_signer.crt" -days 3650 -sha256 -extfile "$TMP/signer_ext.cnf" >/dev/null 2>&1

openssl pkcs12 -export -name "$ALIAS" -inkey "$TMP/signer.key" -in "$DIR/demo_signer.crt" \
  -certfile "$DIR/demo_ca.crt" -out "$DIR/demo_signer.p12" -passout "pass:${P12_PASS}" >/dev/null 2>&1

echo "OK: $DIR/demo_ca.crt, $DIR/demo_signer.crt, $DIR/demo_signer.p12 (alias=$ALIAS, пароль по умолчанию: $P12_PASS)"
