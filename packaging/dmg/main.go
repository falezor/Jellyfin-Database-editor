// Usage: go run . "/path/to/Jellyfin DB Editor.app" output.dmg
package main

import (
	"image"
	"image/color"
	"image/png"
	"log"
	"math"
	"os"
	"path/filepath"

	"github.com/leaanthony/dmg/dmg"
)

const (
	title  = "Jellyfin DB Editor"
	width  = 640
	height = 360
	iconY  = 156
)

// Rounded line segments keep the arrow smooth at Finder's native scale.
func distance(x, y, x1, y1, x2, y2 float64) float64 {
	dx, dy := x2-x1, y2-y1
	t := ((x-x1)*dx + (y-y1)*dy) / (dx*dx + dy*dy)
	t = math.Max(0, math.Min(1, t))
	return math.Hypot(x-x1-t*dx, y-y1-t*dy)
}

func background(path string) error {
	canvas := image.NewRGBA(image.Rect(0, 0, width, height))
	for row := range height {
		for col := range width {
			x, y := float64(col-width/2), float64(row-iconY)
			shaft := distance(x, y, -46, 0, 44, 0)
			head := distance(x, math.Abs(y), 46, 0, 20, 26)
			opacity := math.Max(0, math.Min(1, 5.5-math.Min(shaft, head)))
			shade := float64(row) / height
			blend := func(base, ink float64) uint8 {
				return uint8(base*(1-opacity) + ink*opacity)
			}
			canvas.SetRGBA(col, row, color.RGBA{
				R: blend(249-19*shade, 61-x*0.7),
				G: blend(251-12*shade, 102+x*0.8),
				B: blend(255-4*shade, 208), A: 255,
			})
		}
	}
	file, err := os.Create(path)
	if err != nil {
		return err
	}
	defer file.Close()
	return png.Encode(file, canvas)
}

func build(app, output string) error {
	temp, err := os.MkdirTemp("", "jf-dmg-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(temp)
	arrow := filepath.Join(temp, "arrow.png")
	if err := background(arrow); err != nil {
		return err
	}
	return dmg.Build(dmg.Options{
		Backend:                dmg.BackendNative,
		VolumeName:             title,
		OutputPath:             output,
		Files:                  map[string]string{title + ".app": app},
		AddApplicationsSymlink: true,
		VolumeIcon:             filepath.Join(app, "Contents", "Resources", "Editor.icns"),
		Window:                 dmg.WindowConfig{X: 180, Y: 140, Width: width, Height: height},
		Icon:                   dmg.IconConfig{Size: 112, TextSize: 13, GridSpace: 100},
		Background:             &dmg.BackgroundConfig{File: arrow},
		IconPositions: map[string]dmg.IconPosition{
			title + ".app": {X: 150, Y: iconY},
			"Applications": {X: width - 150, Y: iconY},
		},
	})
}

func main() {
	if len(os.Args) != 3 {
		log.Fatal("usage: build-dmg application.app output.dmg")
	}
	if err := build(os.Args[1], os.Args[2]); err != nil {
		log.Fatal(err)
	}
}
