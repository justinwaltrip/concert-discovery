.PHONY: test demo run clean

test:
	python3 -m unittest discover -s tests -v

demo:
	python3 -m concert_discovery --demo

# Live run. Requires TICKETMASTER_API_KEY in the environment.
run:
	python3 -m concert_discovery

clean:
	rm -rf out cache
