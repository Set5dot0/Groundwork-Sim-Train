//go:build windows

package main

import (
	"syscall"
	"unsafe"
)

var moveFile = syscall.NewLazyDLL("kernel32.dll").NewProc("MoveFileW")

func moveWithoutOverwrite(from, to string) error {
	src, err := syscall.UTF16PtrFromString(from)
	if err != nil {
		return err
	}
	dst, err := syscall.UTF16PtrFromString(to)
	if err != nil {
		return err
	}
	ok, _, err := moveFile.Call(uintptr(unsafe.Pointer(src)), uintptr(unsafe.Pointer(dst)))
	if ok == 0 {
		return err
	}
	return nil
}
