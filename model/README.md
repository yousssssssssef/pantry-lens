# Embedded encoder

The unmodified ONNX graph and tokenizer are from [sentence-transformers/all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41) under the [Apache License 2.0](LICENSE). See the [model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) for contributors, training sources, intended uses and citation. No fine-tuning was performed. The files here are model.onnx from the onnx directory and tokenizer.json from the repository root.

Run `shasum -a 256 -c SHA256SUMS` in this directory before rebuilding the embeddings. The matrices generated in ../data are caches keyed by model, tokenizer, indexed text and pooling settings. Remove the relevant matrix to force a local rebuild.
