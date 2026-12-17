.PHONY: test demo run clean link-local sync-local sone sone-stop sone-token

test:
	python3 -m unittest discover -s tests -v

demo:
	python3 -m concert_discovery --demo

# Live run. Requires TICKETMASTER_API_KEY in the environment.
run:
	python3 -m concert_discovery

clean:
	rm -rf out cache

# Symlink the private local-data checkout (sibling dir) into this tree.
LOCAL_DATA ?= ../concert-discovery-local
link-local:
	@test -d "$(LOCAL_DATA)" || { echo "missing $(LOCAL_DATA); clone justinwaltrip/concert-discovery-local there"; exit 1; }
	ln -sfn "$(LOCAL_DATA)/venues.txt" venues.txt
	ln -sfn "$(LOCAL_DATA)/artists.txt" artists.txt
	ln -sfn "$(LOCAL_DATA)/comedians.txt" comedians.txt
	ln -sfn "$(LOCAL_DATA)/config.local.toml" config.local.toml
	ln -sfn "../$(LOCAL_DATA)/fixtures/events.local.json" fixtures/events.local.json

# Commit and push any changes in the private local-data checkout.
sync-local:
	@test -d "$(LOCAL_DATA)/.git" || { echo "no local data checkout at $(LOCAL_DATA)"; exit 0; }
	@if [ -n "$$(git -C "$(LOCAL_DATA)" status --porcelain)" ]; then \
		git -C "$(LOCAL_DATA)" add -A; \
		git -C "$(LOCAL_DATA)" commit -q -m "Sync local data $$(date '+%Y-%m-%d %H:%M')"; \
		echo "committed local data changes"; \
	fi
	@if [ -n "$$(git -C "$(LOCAL_DATA)" log origin/main..HEAD --oneline 2>/dev/null)" ]; then \
		git -C "$(LOCAL_DATA)" pull --rebase --autostash -q && \
		git -C "$(LOCAL_DATA)" push -q origin HEAD && echo "pushed local data"; \
	fi

# Sone in Docker (macOS hosts). Linux-only app; the container runs the amd64
# build under Xvfb, republishes MCP on 5577, and exposes VNC on 5900.
sone:
	docker build --platform linux/amd64 -t sone-mcp sone-container
	docker rm -f sone 2>/dev/null || true
	docker run -d --name sone --restart unless-stopped --platform linux/amd64 \
		-p 5577:5578 -p 5900:5900 -v sone-config:/root/.config/sone sone-mcp

sone-stop:
	docker rm -f sone

# Print the MCP URL (with token) after enabling the server in Sone's settings.
sone-token:
	docker logs sone 2>&1 | grep -o 'http://127.0.0.1:5577/[a-f0-9]*/mcp' | tail -1

