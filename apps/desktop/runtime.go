package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"time"
)

type readyState struct {
	Port         int    `json:"port"`
	InstanceID   string `json:"instance_id"`
	SessionToken string `json:"session_token"`
}

func (ready readyState) url() string {
	return fmt.Sprintf("http://127.0.0.1:%d", ready.Port)
}

func (ready readyState) browserURL() string {
	return ready.url() + "/#session=" + url.QueryEscape(ready.SessionToken)
}

type childProcess struct {
	command *exec.Cmd
	stdin   io.WriteCloser
	done    chan struct{}
	waitErr error
}

func startChild(command *exec.Cmd) (*childProcess, error) {
	stdin, err := command.StdinPipe()
	if err != nil {
		return nil, err
	}
	if err := command.Start(); err != nil {
		_ = stdin.Close()
		return nil, err
	}
	child := &childProcess{command: command, stdin: stdin, done: make(chan struct{})}
	go func() {
		child.waitErr = command.Wait()
		close(child.done)
	}()
	return child, nil
}

func (child *childProcess) stop() {
	// EOF lets the service stop gracefully on Unix and Windows.
	_ = child.stdin.Close()
	shutdown := time.NewTimer(6 * time.Second)
	defer shutdown.Stop()
	select {
	case <-child.done:
	case <-shutdown.C:
		_ = child.command.Process.Kill()
		<-child.done
	}
}

func (child *childProcess) awaitReady(ctx context.Context, path string) (readyState, error) {
	client := &http.Client{
		Timeout:   400 * time.Millisecond,
		Transport: &http.Transport{},
		CheckRedirect: func(_ *http.Request, _ []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
	defer client.CloseIdleConnections()
	ticker := time.NewTicker(100 * time.Millisecond)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return readyState{}, ctx.Err()
		case <-child.done:
			if child.waitErr != nil {
				return readyState{}, child.waitErr
			}
			return readyState{}, errors.New("local service exited before becoming healthy")
		case <-ticker.C:
			var ready readyState
			payload, err := os.ReadFile(path)
			if err == nil && json.Unmarshal(payload, &ready) == nil &&
				ready.SessionToken != "" && probeReady(client, ready) {
				return ready, nil
			}
		}
	}
}

func probeReady(client *http.Client, ready readyState) bool {
	if ready.Port < 1 || ready.Port > 65535 || ready.InstanceID == "" {
		return false
	}
	response, err := client.Get(ready.url() + "/healthz")
	if err != nil {
		return false
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return false
	}
	var body struct {
		Status     string `json:"status"`
		InstanceID string `json:"instance_id"`
	}
	err = json.NewDecoder(io.LimitReader(response.Body, 4096)).Decode(&body)
	return err == nil && body.Status == "ok" && body.InstanceID == ready.InstanceID
}
