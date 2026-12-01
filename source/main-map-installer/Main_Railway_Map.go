package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"math"
	"os"
	"path/filepath"
	"strings"
)

const (
	stockName         = "main-map.groundwork-simulator-map"
	stockSHA          = "3e19701655bd26f81b9f7c8634b12ba7d71ca3de34fc8f107189cb5f4c7fad42"
	updatedStockSHA   = "7b6952967f08c51c56c0557e05d6a7e257ba46c9bb01a7f9f6953dc638660b1d"
	stockID           = "map-9a76a3b4-af3c-4f3b-aaa3-0c1105a91093"
	projectName       = "project.json"
	metaName          = "manifest.json"
	baseHeightName    = "terrain/base-height.f32"
	runtimeHeightName = "terrain/runtime-height.f32"
	heightByteLength  = 785 * 753 * 4
	gradedName        = "main-map-perimeter-railway-graded.groundwork-simulator-map"
	loadingStopsName  = "main-map-perimeter-railway-loading-stops.groundwork-simulator-map"
)

type routeIdentity struct {
	Title string
	ID    string
	Slug  string
}

var knownRoutes = map[string]routeIdentity{
	"main-map-quarry-railway.groundwork-simulator-map": {
		"MAIN MAP v2 - Quarry Railway",
		"map-cdaee8a9-a4c2-55f5-9636-d5b4b947c4ae",
		"main-map-v2-quarry-railway",
	},
	"main-map-quarry-mountain-railway.groundwork-simulator-map": {
		"MAIN MAP v2 - Quarry Mountain Railway",
		"map-0e745cd1-cf28-5c8c-a325-39fe39fa1911",
		"main-map-v2-quarry-mountain-railway",
	},
	"main-map-perimeter-railway.groundwork-simulator-map": {
		"MAIN MAP v2 - Perimeter Railway",
		"map-25202eef-3791-5824-8838-af755979fe64",
		"main-map-v2-perimeter-railway",
	},
	gradedName: {
		"MAIN MAP v2 - Perimeter Railway (Graded)",
		"map-9e4b74f0-3b31-5eb5-ad9a-5c017936758c",
		"main-map-v2-perimeter-railway-graded",
	},
	loadingStopsName: {
		"MAIN MAP v2 - Perimeter Railway (Loading Stops)",
		"map-7cde0c7b-fd83-5c39-b647-661e97abc8a8",
		"main-map-v2-perimeter-railway-loading-stops",
	},
}

type edit struct {
	Offset int    `json:"offset"`
	Remove int    `json:"remove"`
	Insert []byte `json:"utf8_base64"`
}

type heightSpan struct {
	Offset int    `json:"offset"`
	Values []byte `json:"f32_base64"`
}

type terrainEdit struct {
	Member     string       `json:"member"`
	SourceSHA  string       `json:"source_sha256"`
	ResultSHA  string       `json:"result_sha256"`
	ByteLength int          `json:"byte_length"`
	Spans      []heightSpan `json:"spans"`
}

type delta struct {
	SourceSHA   string        `json:"source_archive_sha256"`
	Project     string        `json:"project_member"`
	ProjectSHA  string        `json:"project_sha256"`
	Edits       []edit        `json:"replacements"`
	Manifest    []byte        `json:"manifest_utf8_base64"`
	Destination string        `json:"destination_file"`
	ContentSHA  string        `json:"result_content_sha256"`
	Terrain     []terrainEdit `json:"terrain_replacements"`
}

type manifest struct {
	Name        string            `json:"name"`
	ID          string            `json:"id"`
	Slug        string            `json:"slug"`
	ContentHash string            `json:"contentHash"`
	Entries     map[string]string `json:"entries"`
}

func isSHA(s string) bool {
	_, err := hex.DecodeString(s)
	return len(s) == sha256.Size*2 && err == nil
}

func loadDelta(path string) (delta, string, error) {
	var d delta
	file, err := os.Open(path)
	if err != nil {
		return d, "", err
	}
	defer file.Close()
	decoder := json.NewDecoder(file)
	decoder.DisallowUnknownFields()
	if err = decoder.Decode(&d); err != nil {
		return d, "", fmt.Errorf("invalid map delta: %w", err)
	}
	if err = decoder.Decode(new(any)); err != io.EOF {
		return d, "", errors.New("unexpected data after the map delta")
	}
	route, known := knownRoutes[d.Destination]
	if (d.SourceSHA != stockSHA && d.SourceSHA != updatedStockSHA) || d.Project != projectName || !known ||
		!isSHA(d.ProjectSHA) || !isSHA(d.ContentSHA) || len(d.Edits) == 0 {
		return d, "", errors.New("the map delta does not target the supported MAIN MAP v2 archive")
	}
	var m manifest
	if err = json.Unmarshal(d.Manifest, &m); err != nil {
		return d, "", fmt.Errorf("invalid railway map manifest: %w", err)
	}
	if m.Name != route.Title || m.ID != route.ID || m.Slug != route.Slug ||
		m.ContentHash != d.ContentSHA ||
		m.Entries["project"] != d.Project || m.Entries["manifest"] != metaName {
		return d, "", errors.New("the railway map manifest is missing its separate identity or expected content hash")
	}
	if err = verifyTerrainSpec(d, m); err != nil {
		return d, "", err
	}
	return d, m.Name, nil
}

func verifyTerrainSpec(d delta, m manifest) error {
	if d.Destination != gradedName && d.Destination != loadingStopsName {
		if len(d.Terrain) != 0 {
			return errors.New("terrain edits are supported only for graded perimeter layouts")
		}
		return nil
	}
	if len(d.Terrain) != 2 || m.Entries["baseHeight"] != baseHeightName ||
		m.Entries["runtimeHeight"] != runtimeHeightName {
		return errors.New("the perimeter delta requires base and runtime height edits")
	}
	seen := make(map[string]bool)
	for _, terrain := range d.Terrain {
		if seen[terrain.Member] || (terrain.Member != baseHeightName && terrain.Member != runtimeHeightName) ||
			terrain.ByteLength != heightByteLength || !isSHA(terrain.SourceSHA) || !isSHA(terrain.ResultSHA) ||
			terrain.SourceSHA == terrain.ResultSHA || len(terrain.Spans) == 0 {
			return errors.New("invalid or duplicate graded terrain member")
		}
		seen[terrain.Member] = true
	}
	return nil
}

func readMember(f *zip.File) ([]byte, error) {
	src, err := f.Open()
	if err != nil {
		return nil, err
	}
	defer src.Close()
	data, err := io.ReadAll(src)
	if err != nil {
		return nil, fmt.Errorf("read %s: %w", f.Name, err)
	}
	return data, nil
}

func patchProject(original []byte, d delta) ([]byte, error) {
	if fmt.Sprintf("%x", sha256.Sum256(original)) != d.ProjectSHA {
		return nil, errors.New("the installed map project does not match the railway delta")
	}
	var output bytes.Buffer
	prev := 0
	for _, e := range d.Edits {
		if e.Offset < prev || e.Offset > len(original) || e.Remove < 0 || e.Remove > len(original)-e.Offset {
			return nil, errors.New("the map delta contains overlapping or out-of-bounds edits")
		}
		output.Write(original[prev:e.Offset])
		output.Write(e.Insert)
		prev = e.Offset + e.Remove
	}
	output.Write(original[prev:])
	if !json.Valid(output.Bytes()) {
		return nil, errors.New("the patched map project is not valid JSON")
	}
	var old, patched struct{ ID, Slug, Name string }
	var m manifest
	if err := json.Unmarshal(original, &old); err != nil {
		return nil, err
	}
	if err := json.Unmarshal(output.Bytes(), &patched); err != nil {
		return nil, err
	}
	if err := json.Unmarshal(d.Manifest, &m); err != nil {
		return nil, err
	}
	if old.ID != stockID || old.Slug != "main-map-v2" ||
		patched.ID != m.ID || patched.Slug != m.Slug || patched.Name != m.Name {
		return nil, errors.New("the project and manifest IDs, titles or slugs do not match")
	}
	return output.Bytes(), nil
}

func patchTerrain(base *zip.Reader, edit terrainEdit) ([]byte, error) {
	reader, err := base.Open(edit.Member)
	if err != nil {
		return nil, err
	}
	defer reader.Close()
	payload, err := io.ReadAll(reader)
	if err != nil {
		return nil, err
	}
	if len(payload) != edit.ByteLength || fmt.Sprintf("%x", sha256.Sum256(payload)) != edit.SourceSHA {
		return nil, fmt.Errorf("the installed terrain does not match the survey: %s", edit.Member)
	}
	previous := 0
	for _, span := range edit.Spans {
		if span.Offset < previous || span.Offset > len(payload) || span.Offset%4 != 0 ||
			len(span.Values) == 0 || len(span.Values)%4 != 0 || len(span.Values) > len(payload)-span.Offset {
			return nil, fmt.Errorf("overlapping or out-of-bounds terrain edits in %s", edit.Member)
		}
		for off := 0; off < len(span.Values); off += 4 {
			y := float64(math.Float32frombits(binary.LittleEndian.Uint32(span.Values[off:])))
			oldY := float64(math.Float32frombits(binary.LittleEndian.Uint32(payload[span.Offset+off:])))
			if math.IsNaN(y) || math.IsInf(y, 0) || y <= oldY {
				return nil, fmt.Errorf("invalid fill height in %s at sample %d", edit.Member, (span.Offset+off)/4)
			}
		}
		copy(payload[span.Offset:], span.Values)
		previous = span.Offset + len(span.Values)
	}
	if fmt.Sprintf("%x", sha256.Sum256(payload)) != edit.ResultSHA {
		return nil, fmt.Errorf("the edited terrain does not match the expected height hash: %s", edit.Member)
	}
	return payload, nil
}

func verifyArchive(archive, original *zip.Reader, d delta, payloads map[string][]byte) error {
	if len(archive.File) != len(original.File) {
		return errors.New("unexpected archive member count")
	}
	digest := sha256.New()
	for i, f := range archive.File {
		ref := original.File[i]
		if f.Name != ref.Name {
			return errors.New("unexpected archive member order")
		}
		if expected, replaced := payloads[f.Name]; replaced {
			data, err := readMember(f)
			if err != nil {
				return err
			}
			if !bytes.Equal(data, expected) {
				return fmt.Errorf("%s does not match the railway delta", f.Name)
			}
			if f.Name != metaName {
				digest.Write(data)
			}
		} else {
			if f.CRC32 != ref.CRC32 || f.UncompressedSize64 != ref.UncompressedSize64 {
				return fmt.Errorf("%s does not match the original map", f.Name)
			}
			member, err := f.Open()
			if err != nil {
				return err
			}
			_, err = io.Copy(digest, member)
			member.Close()
			if err != nil {
				return fmt.Errorf("hash %s: %w", f.Name, err)
			}
		}
	}
	if fmt.Sprintf("%x", digest.Sum(nil)) != d.ContentSHA {
		return errors.New("the railway map's generated content hash did not match")
	}
	return nil
}

func verifyInstalled(path string, base *zip.Reader, d delta, payloads map[string][]byte) (bool, error) {
	current, err := zip.OpenReader(path)
	if os.IsNotExist(err) {
		return false, nil
	}
	if err != nil {
		return false, fmt.Errorf("a different file already occupies %s: %w", path, err)
	}
	defer current.Close()
	if err = verifyArchive(&current.Reader, base, d, payloads); err != nil {
		return false, fmt.Errorf("preserved a different map at %s: %w", path, err)
	}
	return true, nil
}

func stageArchive(out *os.File, base *zip.Reader, payloads map[string][]byte) error {
	writer := zip.NewWriter(out)
	for _, f := range base.File {
		if payload, replaced := payloads[f.Name]; replaced {
			hdr := zip.FileHeader{Name: f.Name, Method: zip.Deflate}
			hdr.SetModTime(f.Modified)
			dst, err := writer.CreateHeader(&hdr)
			if err != nil {
				return err
			}
			if _, err = dst.Write(payload); err != nil {
				return err
			}
		} else {
			// Keep every untouched item byte for byte, including compressed data.
			if err := writer.Copy(f); err != nil {
				return fmt.Errorf("copy %s: %w", f.Name, err)
			}
		}
	}
	if err := writer.Close(); err != nil {
		return err
	}
	return out.Sync()
}

func installMap(folder string, d delta) (string, bool, error) {
	src := filepath.Join(folder, stockName)
	dst := filepath.Join(folder, d.Destination)
	file, err := os.Open(src)
	if err != nil {
		return dst, false, fmt.Errorf("open the installed main map at %s: %w", src, err)
	}
	defer file.Close()
	stat, err := file.Stat()
	if err != nil {
		return dst, false, err
	}
	if !stat.Mode().IsRegular() {
		return dst, false, errors.New("the installed map must be a regular archive file")
	}
	hash := sha256.New()
	if _, err = io.Copy(hash, file); err != nil {
		return dst, false, err
	}
	actual := fmt.Sprintf("%x", hash.Sum(nil))
	if actual != d.SourceSHA {
		return dst, false, fmt.Errorf("the installed main map does not match this route survey (SHA-256 %s)", actual)
	}
	base, err := zip.NewReader(file, stat.Size())
	if err != nil {
		return dst, false, err
	}
	original, err := base.Open(d.Project)
	if err != nil {
		return dst, false, err
	}
	data, err := io.ReadAll(original)
	original.Close()
	if err != nil {
		return dst, false, err
	}
	project, err := patchProject(data, d)
	if err != nil {
		return dst, false, err
	}
	payloads := map[string][]byte{metaName: d.Manifest, projectName: project}
	for _, terrain := range d.Terrain {
		payload, err := patchTerrain(base, terrain)
		if err != nil {
			return dst, false, err
		}
		payloads[terrain.Member] = payload
	}
	if same, err := verifyInstalled(dst, base, d, payloads); err != nil || same {
		return dst, same, err
	}

	staged, err := os.CreateTemp(folder, ".quarry-railway-*.tmp")
	if err != nil {
		return dst, false, err
	}
	tmp := staged.Name()
	defer os.Remove(tmp)
	writeErr := stageArchive(staged, base, payloads)
	closeErr := staged.Close()
	if writeErr != nil {
		return dst, false, writeErr
	}
	if closeErr != nil {
		return dst, false, closeErr
	}
	if ok, err := verifyInstalled(tmp, base, d, payloads); err != nil || !ok {
		return dst, false, fmt.Errorf("could not verify the temporary railway archive: %v", err)
	}
	if err = moveWithoutOverwrite(tmp, dst); err != nil {
		// Another installer may have published the identical map during staging.
		if same, checkErr := verifyInstalled(dst, base, d, payloads); same && checkErr == nil {
			return dst, true, nil
		}
		return dst, false, fmt.Errorf("could not add the railway map: %w", err)
	}
	return dst, false, nil
}

func run() error {
	maps := flag.String("assets-maps", "", "path to Groundwork Simulator's assets/maps folder")
	patch := flag.String("delta", "", "path to Main_Railway_Map_Delta.json")
	flag.Parse()
	if strings.TrimSpace(*maps) == "" || strings.TrimSpace(*patch) == "" || flag.NArg() != 0 {
		return errors.New("supply -assets-maps and -delta")
	}
	d, title, err := loadDelta(*patch)
	if err != nil {
		return err
	}
	fmt.Println("Checking the installed MAIN MAP v2 and its railway additions...")
	path, present, err := installMap(*maps, d)
	if err != nil {
		return err
	}
	if present {
		fmt.Println("Already installed at " + path)
	} else {
		fmt.Println("Installed at " + path)
	}
	fmt.Println("Start a new game and choose " + title + ".")
	return nil
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
