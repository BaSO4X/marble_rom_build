# Shared HCI paths and byte checks for the marble ROM profile.
hci_front_path=lib64/hw/android.hardware.bluetooth@1.0-impl-qti.so
hci_backend_path=lib64/android.hardware.bluetooth@1.0-impl-qti.so
hci_manifest_path=etc/vintf/manifest/android.hardware.bluetooth-marble.xml
hci_donor_sha=39cde92563b3696f1a1552ce571d08d6ff8147057edae471a843783a8b513324
hci_front_sha=039ba61af58f1bf2d4821374ac300da4334dd598f2d4bfffb5ed128eb40f85ca
hci_backend_sha=ab822ed3bb50803f08ef5b020b96d9139e7d6ee6786c03320d7bb9d02610b85b
hci_manifest_sha=72e16f535563892f0089d878e0cf890b08d009cb01abaf212208a126679df38d

hci_hash_matches() {
  local sum
  [[ -f "$1" ]] && sum=$(sha256sum <"$1") && [[ "$sum" == "$2  -" ]]
}

require_hci_file() {
  local file=$1 expected=$2 component=$3
  if [[ ! -f "$file" ]]; then
    printf 'Missing HCI %s: %s\n' "$component" "$file" >&2
    return 1
  fi
  if ! hci_hash_matches "$file" "$expected"; then
    printf 'Unexpected HCI %s: %s\n' "$component" "$file" >&2
    return 1
  fi
}

validate_hci_donor() {
  local vendor=$1 front="$1/$hci_front_path" backend="$1/$hci_backend_path"
  local manifest="$vendor/$hci_manifest_path"

  # A published AIDL declaration requires both installed libraries.
  if [[ -e "$manifest" || -L "$manifest" ]]; then
    require_hci_file "$manifest" "$hci_manifest_sha" 'installed VINTF declaration'
    require_hci_file "$front" "$hci_front_sha" 'installed front'
  fi
  if hci_hash_matches "$front" "$hci_front_sha"; then
    require_hci_file "$backend" "$hci_backend_sha" 'installed backend'
  else
    require_hci_file "$front" "$hci_donor_sha" 'stock donor'
    # A retry can encounter the backend copied before the front was replaced.
    if [[ -e "$backend" || -L "$backend" ]]; then
      require_hci_file "$backend" "$hci_backend_sha" 'installed backend'
    fi
  fi
}

stage_hci_profile() {
  local prebuilts=$1 vendor=$2
  local front="$prebuilts/android.hardware.bluetooth-impl-marble.so"
  local backend="$prebuilts/${hci_backend_path##*/}"
  local manifest="$prebuilts/${hci_manifest_path##*/}"
  require_hci_file "$front" "$hci_front_sha" 'prebuilt front'
  require_hci_file "$backend" "$hci_backend_sha" 'prebuilt backend'
  require_hci_file "$manifest" "$hci_manifest_sha" 'prebuilt VINTF declaration'
  install -D -m 0644 "$front" "$vendor/$hci_front_path"
  install -D -m 0644 "$backend" "$vendor/$hci_backend_path"
  install -D -m 0644 "$manifest" "$vendor/$hci_manifest_path"
}

validate_hci_profile() {
  local vendor=$1
  require_hci_file "$vendor/$hci_front_path" "$hci_front_sha" 'profile front'
  require_hci_file "$vendor/$hci_backend_path" "$hci_backend_sha" 'profile backend'
  require_hci_file "$vendor/$hci_manifest_path" "$hci_manifest_sha" 'profile VINTF declaration'
}

install_hci_file() {
  local source=$1 target=$2 temporary
  if cmp -s -- "$source" "$target"; then
    return 0
  fi
  mkdir -p -- "$(dirname -- "$target")"
  temporary=$(mktemp -- "$target.XXXXXX")
  if ! install -m 0644 -- "$source" "$temporary" || ! mv -fT -- "$temporary" "$target"; then
    rm -f -- "$temporary"
    return 1
  fi
}
