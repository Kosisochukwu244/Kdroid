from intent import classify

while True:
    text = input("You: ")
    print("Intent:", classify(text))
