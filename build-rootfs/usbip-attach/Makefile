CC ?= gcc
CFLAGS ?= -Os -static -s -Wall -Wextra -Wno-unused-parameter

all: podroid-usbip-attach

podroid-usbip-attach: usbip-attach.c
	$(CC) $(CFLAGS) -o $@ $<

clean:
	rm -f podroid-usbip-attach
