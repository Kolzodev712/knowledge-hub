# Riverlink Packet Framing

This original technical reference describes a fictional framing format.

## Frame layout

A Riverlink frame begins with the marker `RLNK`. The next field is a 16-bit length.

## Error code

If the checksum fails, the receiver returns `RL-E19` and discards the frame.

## Notes

Implementations must not treat a truncated frame as valid. The trailing marker is `KNLR`.
