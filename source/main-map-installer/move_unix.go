//go:build !windows

package main

import "os"

// Link publishes an already-verified archive in the same directory without
// overwriting a concurrent destination. The caller removes the temporary name.
func moveWithoutOverwrite(from, to string) error { return os.Link(from, to) }
