#pragma once
// заглушка для перевірки на комп'ютері: лічильник кадрів USB (з комп'ютером міняється щомілісекунди)
#include <cstdint>
struct usb_serial_jtag_dev_t { struct { uint32_t sof_frame_index : 11; uint32_t rsv : 21; } fram_num; };
inline usb_serial_jtag_dev_t USB_SERIAL_JTAG{};
