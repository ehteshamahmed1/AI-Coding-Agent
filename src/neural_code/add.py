# Written by my agent

def add_numbers(a: int | float, b: int | float) -> int | float:
    """
    Add two numbers and return the result.

    Args:
        a: The first number, either integer or float.
        b: The second number, either integer or float.

    Returns:
        The sum of the two numbers.
    """
    return a + b


if __name__ == "__main__":
    num1 = 5
    num2 = 7
    print(f"The sum of {num1} and {num2} is {add_numbers(num1, num2)}")