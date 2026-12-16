-- Tuya Local LAN TCP:6668 Protocol Framing Foundation (Lua 5.3 / SmartThings Edge)
-- Supports 0x000055AA framing, IEEE 802.3 CRC-32, and v3.3 header formatting.
-- Note: For full local encryption on SmartThings Hub, supply an AES-128-ECB cipher callback
-- (e.g., pure-Lua AES-128 implementation) into `TuyaLan.encode_frame(..., aes_encrypt)`.

local TuyaLan = {}

TuyaLan.PORT = 6668
TuyaLan.PREFIX = 0x000055AA
TuyaLan.SUFFIX = 0x0000AA55

TuyaLan.CMD = {
  SESS_KEY_NEG_START = 0x03,
  SESS_KEY_NEG_RESP  = 0x04,
  SESS_KEY_NEG_FINISH = 0x05,
  CONTROL            = 0x07,
  STATUS             = 0x08,
  HEART_BEAT         = 0x09,
  DP_QUERY           = 0x0A,
  CONTROL_NEW        = 0x0D,
  DP_QUERY_NEW       = 0x10,
}

function TuyaLan.crc32(data)
  local crc = 0xFFFFFFFF
  for i = 1, #data do
    crc = crc ~ data:byte(i)
    for _ = 1, 8 do
      if (crc & 1) ~= 0 then
        crc = (crc >> 1) ~ 0xEDB88320
      else
        crc = crc >> 1
      end
    end
  end
  return (~crc) & 0xFFFFFFFF
end

function TuyaLan.pkcs7_pad(raw, block_size)
  block_size = block_size or 16
  local pad_len = block_size - (#raw % block_size)
  return raw .. string.rep(string.char(pad_len), pad_len)
end

function TuyaLan.pkcs7_unpad(padded)
  if #padded == 0 then return padded end
  local pad_len = padded:byte(#padded)
  if pad_len < 1 or pad_len > 16 or pad_len > #padded then
    return padded
  end
  return padded:sub(1, #padded - pad_len)
end

function TuyaLan.encode_v33_frame(seqno, cmd, json_payload, local_key, aes_ecb_encrypt)
  local body = json_payload
  if cmd ~= TuyaLan.CMD.DP_QUERY and cmd ~= TuyaLan.CMD.HEART_BEAT then
    assert(aes_ecb_encrypt ~= nil, "aes_ecb_encrypt(padded, key) required for v3.3 CONTROL")
    local encrypted = aes_ecb_encrypt(TuyaLan.pkcs7_pad(json_payload, 16), local_key)
    -- v3.3 15-byte version header: "3.3" + 12 zero bytes
    body = "3.3" .. string.rep("\0", 12) .. encrypted
  else
    assert(aes_ecb_encrypt ~= nil, "aes_ecb_encrypt(padded, key) required for v3.3 DP_QUERY")
    body = aes_ecb_encrypt(TuyaLan.pkcs7_pad(json_payload, 16), local_key)
  end

  -- Length covers payload + 4-byte CRC + 4-byte suffix
  local total_len = #body + 8
  local header_and_body = string.pack(">I4I4I4I4", TuyaLan.PREFIX, seqno, cmd, total_len) .. body
  local crc = TuyaLan.crc32(header_and_body)
  return header_and_body .. string.pack(">I4I4", crc, TuyaLan.SUFFIX)
end

return TuyaLan
