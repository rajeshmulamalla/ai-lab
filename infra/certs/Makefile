OUT ?= out

.PHONY: all issue-node clean

all:
	bash init-ca.sh
	bash issue-node-cert.sh "$(OUT)" rag-chatbot

issue-node:
	@test -n "$(NAME)" || { echo "usage: make issue-node NAME=<node-name>" >&2; exit 1; }
	bash issue-node-cert.sh "$(OUT)" "$(NAME)"

clean:
	rm -rf "$(OUT)"
