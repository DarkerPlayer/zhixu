package main

import (
	"context"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"testing"
	"time"
)

func TestHealthRequiresMatchingChild(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/healthz" {
			http.NotFound(w, r)
			return
		}
		_, _ = w.Write([]byte(`{"status":"ok","instance_id":"child-a"}`))
	}))
	defer server.Close()

	_, port, err := net.SplitHostPort(server.Listener.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	number, err := strconv.Atoi(port)
	if err != nil {
		t.Fatal(err)
	}
	if probeReady(server.Client(), readyState{Port: number, InstanceID: "child-b"}) {
		t.Fatal("recognized a different process as the launched child")
	}
	if !probeReady(server.Client(), readyState{Port: number, InstanceID: "child-a"}) {
		t.Fatal("did not recognize the launched child")
	}
}

func TestChildStopsOnStdinClose(t *testing.T) {
	marker := filepath.Join(t.TempDir(), "shutdown")
	command := exec.Command(os.Args[0], "-test.run=^TestLifecycleHelper$")
	command.Env = append(os.Environ(), "ZHIXU_TEST_CHILD_STOP="+marker)
	child, err := startChild(command)
	if err != nil {
		t.Fatal(err)
	}
	child.stop()
	if child.waitErr != nil {
		t.Fatalf("child did not exit gracefully: %v", child.waitErr)
	}
	if _, err := os.Stat(marker); err != nil {
		t.Fatalf("child did not observe EOF: %v", err)
	}
}

func TestChildReportsEarlyCrashDuringStartup(t *testing.T) {
	command := exec.Command(os.Args[0], "-test.run=^TestLifecycleHelper$")
	command.Env = append(os.Environ(), "ZHIXU_TEST_CHILD_CRASH=1")
	child, err := startChild(command)
	if err != nil {
		t.Fatal(err)
	}
	defer child.stop()
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	_, err = child.awaitReady(ctx, filepath.Join(t.TempDir(), "ready.json"))
	exit, ok := err.(*exec.ExitError)
	if !ok || exit.ExitCode() != 7 {
		t.Fatalf("expected managed child exit status 7, got %v", err)
	}
}

func TestLifecycleHelper(t *testing.T) {
	if os.Getenv("ZHIXU_TEST_CHILD_CRASH") != "" {
		os.Exit(7)
	}
	if marker := os.Getenv("ZHIXU_TEST_CHILD_STOP"); marker != "" {
		if _, err := io.Copy(io.Discard, os.Stdin); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(marker, []byte("EOF"), 0600); err != nil {
			t.Fatal(err)
		}
	}
}
